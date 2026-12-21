"""Platform measurement and optional ground-loading direct-pressure tester."""
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

from PyQt5 import QtCore, QtGui, QtWidgets as Q
from .plots import Plot
from .recording import Recording
from .saved_runs import default_capture_dir
from .weight import Weight, META
from .pressure_ui import PressureTab, PRESSURE_FIELDS, BoldTabWidget
from .festo_link import FestoLink, OfflineTwinLink, TwinFestoLink, validate_twin_ip
from .simulated_sensors import frames
from .realistic_simulator import RealisticPlant, SCENARIOS
from .distance import DEFAULT_POINTS, level_span

from . import __version__
from .acquisition import SerialInput, TcpInput
from .measurement import (POINTS, FRESH_S, SKEW_S, History, axis_mapping, geometry,
                          gravity_up, tilt, predict, encoder_window, attitude_window,
                          circular_difference, comparison)
from .protocols import EncoderParser, WitParser

FIELDS = [
    "utc", "kind", "case_id", "reference", "encoder_channel", "encoder_sign",
    "encoder_raw_mm", "encoder_zero_mm", "encoder_height_mm", "encoder_millis",
    "encoder_host_s", "imu_host_s", "skew_s", "imu_roll_raw_deg", "imu_pitch_raw_deg",
    "imu_yaw_raw_deg", "roll_deg", "pitch_deg", "zero_roll_deg", "zero_pitch_deg",
    "roll_delta_deg", "pitch_delta_deg", "accel_x_g", "accel_y_g", "accel_z_g",
    "gyro_x_dps", "gyro_y_dps", "gyro_z_dps", "axis_map", "geometry",
    "height_FL_mm", "height_FR_mm", "height_RC_mm", "min_sampled_lift_mm",
    "window_s", "encoder_span_mm", "tilt_span_deg", "stable",
    "reference_prediction_mm", "validation_error_mm", "assessment",
]
FIELDS += META + PRESSURE_FIELDS + ["measurement_source", "output_mode", "test_endpoint"]
DEFAULT_CONFIG = Path.home() / ".platform_measurement_tester.json"
DEFAULT_TWIN_CONFIG = Path.home() / ".platform_measurement_tester_twin.json"
DEFAULT_REALISTIC_CONFIG = Path.home() / ".platform_measurement_tester_realistic_twin.json"


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def fmt(value, decimals=2):
    return "—" if value is None or value == "" else f"{value:.{decimals}f}"


class StartupSensorsDialog(Q.QDialog):
    """Convenience view of the existing sensor connections and software datums."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner=owner
        self.setWindowTitle("Connect measurement sensors")
        self.setModal(True)
        self.setMinimumWidth(720)
        layout=Q.QVBoxLayout(self)
        guide=Q.QLabel("Connect both sensors. Confirm the platform is at the parked position before zeroing.")
        guide.setWordWrap(True)
        layout.addWidget(guide)
        devices=Q.QHBoxLayout()
        layout.addLayout(devices)
        eg=Q.QGroupBox("Linear encoder")
        ig=Q.QGroupBox("Inclinometer")
        devices.addWidget(eg,1)
        devices.addWidget(ig,1)
        e=Q.QFormLayout(eg)
        a=Q.QFormLayout(ig)
        for form in (e,a):form.setRowWrapPolicy(Q.QFormLayout.DontWrapRows)
        e.addRow(Q.QLabel(f"{owner.eport.currentText()} · {owner.ebaud.value()} baud"))
        a.addRow(Q.QLabel(f"{owner.iport.currentText()} · {owner.ibaud.value()} baud"))
        self.encoder_title=Q.QLabel("Corrected position (mm)")
        self.encoder_title.setMinimumWidth(self.encoder_title.fontMetrics().horizontalAdvance("Corrected position (mm)")+4)
        self.height=owner._readout(10,True)
        self.roll=owner._readout(10,True)
        self.pitch=owner._readout(10,True)
        e.addRow(self.encoder_title,self.height)
        a.addRow("Roll (°)",self.roll)
        a.addRow("Pitch (°)",self.pitch)
        self.encoder_status=Q.QLabel("Disconnected")
        self.imu_status=Q.QLabel("Disconnected")
        for form,label in ((e,self.encoder_status),(a,self.imu_status)):
            label.setWordWrap(True)
            label.setMinimumHeight(label.fontMetrics().height()*4+4)
            form.addRow(label)
        self.datum_status=Q.QLabel("Datums not set")
        self.datum_status.setWordWrap(True)
        layout.addWidget(self.datum_status)
        self.message=Q.QLabel("")
        self.message.setWordWrap(True)
        self.message.setMinimumHeight(self.message.fontMetrics().height()*2)
        layout.addWidget(self.message)
        buttons=Q.QHBoxLayout()
        layout.addLayout(buttons)
        self.connect_btn=Q.QPushButton("Connect both sensors")
        self.connect_btn.clicked.connect(self._connect_both)
        self.zero_btn=Q.QPushButton("Zero both sensors")
        self.zero_btn.clicked.connect(self._zero_both)
        buttons.addWidget(self.connect_btn)
        buttons.addWidget(self.zero_btn)
        self.continue_btn=Q.QPushButton("Continue to tester")
        self.continue_btn.clicked.connect(self._continue)
        layout.addWidget(self.continue_btn)
        self.continue_btn.setAutoDefault(False)
        self.connect_btn.setAutoDefault(False)
        self.zero_btn.setAutoDefault(False)
        self.refresh()

    def _connect_both(self):
        o=self.owner
        self.message.setText("Connecting sensors…")
        # _connect toggles individual connections; only invoke it for a
        # missing connection, so a successful port survives a retry.
        if o.enc is None:o._connect("encoder")
        if o.imu is None:o._connect("imu")
        self.message.setText("Both ports opened. Wait for stable readings." if
                             o.enc is not None and o.imu is not None else
                             "Connection incomplete. See individual sensor status; retry or continue to Setup.")
        self.refresh()

    def _zero_both(self):
        o=self.owner
        # Reuse the existing synchronisation and stationary-window checks;
        # never use a startup-specific (weaker) definition of zero.
        o._zero(True,True)
        self.message.setText(o.msg.text())
        self.refresh()

    def _continue(self):
        o=self.owner
        now=time.monotonic()
        row=o._row(now,True)
        ready=bool(o.enc is not None and o.imu is not None and
                   o.ezero is not None and o.azero is not None and
                   row["stable"])
        # Full Setup remains available. A successful startup goes directly
        # to the appropriate working tab, without arming the platform.
        o.tabs.setCurrentIndex((2 if o.live else 1) if ready else 0)
        self.accept()

    def refresh(self, now=None, row=None, avg=None):
        o=self.owner
        now=time.monotonic() if now is None else now
        row=o._row(now) if row is None else row
        avg=o._row(now,True) if avg is None else avg
        def signed(v,n):return "—" if v is None or v=="" else f"{v:+.{n}f}"
        raw=row["encoder_raw_mm"]
        h=row["encoder_height_mm"] if o.ezero is not None else (
            raw*o._encoder_sign() if raw!="" else "")
        r=row["roll_delta_deg"] if o.azero is not None else row["roll_deg"]
        p=row["pitch_delta_deg"] if o.azero is not None else row["pitch_deg"]
        self.encoder_title.setText("Lift (mm)" if o.ezero is not None else "Corrected position (mm)")
        self.height.setText(signed(h,2))
        self.roll.setText(signed(r,3))
        self.pitch.setText(signed(p,3))
        for label,kind,hist,parser,zero in (
                (self.encoder_status,"encoder",o.eh,o.ep,o.ezero),
                (self.imu_status,"imu",o.ah,o.ip,o.azero)):
            status=o._status(kind,hist,parser,now)
            label.setText(status+"\n"+("Zero established" if zero is not None else "Not zeroed"))
            label.setStyleSheet("color:#16803c;" if hist.latest(now) and zero is not None
                                else "color:#ad1e1e;" if o.last_error[kind] else "")
        both=o.enc is not None and o.imu is not None
        self.connect_btn.setEnabled(not both)
        self.zero_btn.setEnabled(both)
        zeroed=o.ezero is not None and o.azero is not None
        stable=bool(avg["stable"] and both)
        if stable:
            msg="Both sensors stable — datums established" if zeroed else "Both sensors stable — ready to zero"
        else:
            msg="Waiting for fresh, stationary readings" if both else "Connect both sensors or continue to Setup"
        self.datum_status.setText(msg)
        self.datum_status.setStyleSheet("font-weight:bold;color:#16803c;" if stable else "color:#c45a00;")


class Tester(Q.QWidget):
    def __init__(self, config, live=False, link_factory=FestoLink, *, twin=False, twin_ip=None, realistic=None, usb_scale=False):
        super().__init__()
        self.config = Path(config)
        if (live and twin) or (twin_ip is not None and not twin):
            raise ValueError("Twin and live output are mutually exclusive")
        if realistic is not None and (not twin or live or twin_ip is not None):
            raise ValueError("Realistic simulator requires offline --twin; no live or EasyIP output")
        if usb_scale and (not twin or live or twin_ip is not None):
            raise ValueError("USB scale rehearsal requires offline --twin, without --twin-ip")
        self.usb_scale = bool(usb_scale)
        self.realistic_plant = RealisticPlant(realistic) if realistic is not None else None
        self.twin = bool(twin)
        self.twin_ip = validate_twin_ip(twin_ip) if twin_ip is not None else None
        self.live=live or twin;self.link_factory=link_factory;self.pressure=None
        if twin:
            self.link_factory = TwinFestoLink if self.twin_ip else OfflineTwinLink
        mode = ("REALISTIC OFFLINE SIMULATOR" if realistic is not None else "TWIN — SIMULATED SENSORS" if twin else "LIVE pressure control" if live else "measurement only")
        if self.usb_scale:
            mode += " — REAL USB SCALE"
        self.setWindowTitle(f"Platform Measurement Tester {__version__} — "+mode)
        self.resize(960, 850)
        self.enc = self.imu = None
        self.ep, self.ip = EncoderParser(), WitParser()
        self.eh, self.ah, self.acc, self.gyro = (History() for _ in range(4))
        self.ezero = self.azero = None
        self.last_millis = None
        self.points = None
        self.mapping = axis_mapping("X,Y,Z")
        self.map_text = "X,Y,Z"
        self.baselines = {}
        self.recording = None
        self.current = None
        self.sessions = []
        self._reviewed_counts = None
        self.recovery = self.config.resolve().parent / (self.config.stem + "_recovery")
        self.last_plot = 0.0
        self.last_log = None
        self.last_error = {"encoder": "", "imu": ""}
        self.saved_sensor_ports=False
        self.startup_dialog=None
        self._build()
        # User-provided distances; saved geometry, if present, overrides them.
        for pt,coords in DEFAULT_POINTS.items():
            for w,v in zip(self.coord[pt],coords):w.setText(f"{v:g}")
        self._apply_geometry()
        self._load_config()
        if self.twin:
            self._setup_twin()
        self._restore_sessions()
        self._enable_controls()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(25)

    def _readout(self, width=13, large=False):
        w=Q.QLabel("—")
        font=QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        font.setStyleHint(QtGui.QFont.Monospace); font.setFixedPitch(True)
        if large: font.setPointSize(17); font.setBold(True)
        w.setFont(font)
        fm=QtGui.QFontMetrics(font)
        w.setFixedWidth(fm.horizontalAdvance("0"*width)+8)
        w.setFixedHeight(fm.height()+6)
        w.setAlignment(QtCore.Qt.AlignRight|QtCore.Qt.AlignVCenter)
        return w

    def _fixed_status(self, label=""):
        w=Q.QLabel(label)
        w.setSizePolicy(Q.QSizePolicy.Ignored,Q.QSizePolicy.Fixed)
        w.setMinimumHeight(w.fontMetrics().height()+5)
        return w

    def _build(self):
        outer=Q.QVBoxLayout(self)
        if self.twin:
            self.twin_banner=Q.QLabel("TWIN TEST — SIMULATED ENCODER / IMU — " +
                ("EasyIP emulator: "+self.twin_ip if self.twin_ip else "OFFLINE, NO NETWORK OUTPUT"))
            if self.realistic_plant is not None:
                self.twin_banner.setText("REALISTIC OFFLINE SIMULATOR — "+self.realistic_plant.scenario+" — NO NETWORK OUTPUT; fits: 0/83 kg; interpolated between, clamped above 83 kg")
            if self.usb_scale:
                self.twin_banner.setText(self.twin_banner.text()+" | REAL USB SCALE ONLY — platform measurements simulated")
            self.twin_banner.setStyleSheet("background:#fff0bf;color:#523b00;font-weight:bold;padding:6px;")
            self.twin_banner.setWordWrap(True)
            outer.addWidget(self.twin_banner)
        # The largest tab can exceed a smaller monitor's available height
        # (especially with Windows DPI scaling). Keep the window resizable,
        # with only the tab area scrolling; global Hold/park stay outside.
        self.tabs=BoldTabWidget()
        self.tab_scroll=Q.QScrollArea()
        self.tab_scroll.setFrameShape(Q.QFrame.NoFrame)
        self.tab_scroll.setWidgetResizable(True)
        self.tab_scroll.setWidget(self.tabs)
        outer.addWidget(self.tab_scroll,1)
        self.setStyleSheet(
            "QTabBar::tab { padding: 5px 12px; border: 1px solid #b9b9b9; "
            "border-bottom: 2px solid #b9b9b9; background: #eaeaea; color: #222; }"
            "QTabBar::tab:selected { font-weight: bold; color: #123f82; background: #dceaff; border-bottom: 2px solid #2869b1; }"
        )
        setup=Q.QWidget(); capture=Q.QWidget(); review=Q.QWidget()
        self.tabs.addTab(setup,"Setup")
        self.tabs.addTab(capture,"Capture")
        self.tabs.addTab(review,"Review && Save")
        self.tabs.currentChanged.connect(lambda _: self._review() if self.tabs.currentIndex()==3 else None)
        layout=Q.QVBoxLayout(setup)
        devices=Q.QHBoxLayout(); layout.addLayout(devices)
        eg,ig=Q.QGroupBox("Linear encoder (Teensy)"),Q.QGroupBox("Inclinometer (JY901)")
        devices.addWidget(eg,1); devices.addWidget(ig,1)
        e,i=Q.QFormLayout(eg),Q.QFormLayout(ig); self.eform=e
        self.transport=Q.QComboBox(); self.transport.addItems(["Serial","TCP"])
        self.eport=Q.QComboBox(); self.eport.setEditable(True)
        self.ebaud=Q.QSpinBox(); self.ebaud.setRange(1200,1000000); self.ebaud.setValue(57600)
        self.host=Q.QLineEdit("192.168.1.126")
        self.tport=Q.QSpinBox(); self.tport.setRange(1,65535); self.tport.setValue(10016)
        self.ch=Q.QSpinBox(); self.ch.setRange(0,5)
        self.invert=Q.QCheckBox("Invert encoder direction"); self.invert.setChecked(self.live)
        self.invert.setToolTip("Check if the raw encoder count decreases when the platform rises. Raw CSV data stays unchanged.")
        self.iport=Q.QComboBox(); self.iport.setEditable(True)
        self.ibaud=Q.QSpinBox(); self.ibaud.setRange(1200,1000000); self.ibaud.setValue(115200)
        self.ebtn=Q.QPushButton("Connect encoder"); self.ibtn=Q.QPushButton("Connect IMU")
        self.ebtn.clicked.connect(lambda:self._connect("encoder"))
        self.ibtn.clicked.connect(lambda:self._connect("imu"))
        for label,w in (("Transport",self.transport),("Serial port",self.eport),("Baud",self.ebaud),
                        ("TCP host",self.host),("TCP port",self.tport),("Channel",self.ch)):
            e.addRow(label,w)
        e.addRow(self.invert); e.addRow(self.ebtn)
        self.prec=Q.QPushButton("Request P2 / I50")
        self.prec.clicked.connect(self._configure_encoder); e.addRow(self.prec)
        self.eraw=self._readout(); e.addRow("Raw position (mm)",self.eraw)
        self.esigned=self._readout(); e.addRow("Corrected position (mm)",self.esigned)
        for label,w in (("Serial port",self.iport),("Baud",self.ibaud)):
            i.addRow(label,w)
        i.addRow(self.ibtn)
        self.imap=Q.QLineEdit("X,Y,Z")
        self.apply_map=Q.QPushButton("Apply axis mapping"); self.apply_map.clicked.connect(self._apply_mapping)
        i.addRow("Platform axes from sensor",self.imap); i.addRow(self.apply_map)
        self.iraw=self._readout(31); i.addRow("Raw R / P / Y (deg)",self.iraw)
        self.itilt=self._readout(21); i.addRow("Mapped R / P (deg)",self.itilt)
        self.refresh=Q.QPushButton("Refresh serial ports"); self.refresh.clicked.connect(self._ports); i.addRow(self.refresh)
        if not self.twin:self._ports()

        geo=Q.QGroupBox("Measurement coordinates (mm) — +X forward, +Y left, +Z up")
        gl=Q.QGridLayout(geo); layout.addWidget(geo)
        for col,label in enumerate(["Point","X","Y","Z"]): gl.addWidget(Q.QLabel(label),0,col)
        self.coord={}; self.heights={}
        for row,p in enumerate(POINTS,1):
            gl.addWidget(Q.QLabel(p),row,0); self.coord[p]=[]
            for col in range(1,4):
                field=Q.QLineEdit("0" if col==3 else "")
                field.setPlaceholderText("Enter coordinate")
                self.coord[p].append(field); gl.addWidget(field,row,col)
        self.ref=Q.QComboBox(); self.ref.addItems(POINTS)
        self.apply_geo=Q.QPushButton("Apply geometry"); self.apply_geo.clicked.connect(self._apply_geometry)
        gl.addWidget(Q.QLabel("Encoder position"),4,0); gl.addWidget(self.ref,4,1)
        gl.addWidget(self.apply_geo,4,2); self.geo_status=Q.QLabel("Geometry not configured"); gl.addWidget(self.geo_status,4,3)
        sr=Q.QHBoxLayout(); layout.addLayout(sr)
        self.save_config=Q.QPushButton("Save settings"); self.save_config.clicked.connect(self._save_config); sr.addWidget(self.save_config)
        sr.addStretch()
        self.window=Q.QDoubleSpinBox(); self.window.setRange(0.5,10); self.window.setValue(2); self.window.setSuffix(" s")
        sr.addWidget(Q.QLabel("Average window")); sr.addWidget(self.window)
        layout.addStretch()

        cl=Q.QVBoxLayout(capture)
        datum=Q.QHBoxLayout(); cl.addLayout(datum)
        self.zero_both=Q.QPushButton("Zero both at parked datum"); self.zero_both.clicked.connect(lambda:self._zero(True,True))
        self.ezero_btn=Q.QPushButton("Zero encoder"); self.ezero_btn.clicked.connect(lambda:self._zero(True,False))
        self.izero_btn=Q.QPushButton("Zero inclination"); self.izero_btn.clicked.connect(lambda:self._zero(False,True))
        for b in (self.zero_both,self.ezero_btn,self.izero_btn): datum.addWidget(b)
        self.stability=self._fixed_status("Waiting for sensors"); datum.addWidget(self.stability,1)

        readings=Q.QHBoxLayout(); cl.addLayout(readings)
        height=Q.QGroupBox("Encoder"); tiltbox=Q.QGroupBox("Inclinometer"); estimates=Q.QGroupBox("Point lifts (mm)")
        readings.addWidget(height,1); readings.addWidget(tiltbox,1); readings.addWidget(estimates,1)
        h=Q.QFormLayout(height); t=Q.QFormLayout(tiltbox); g=Q.QFormLayout(estimates)
        self.hlabel=Q.QLabel("Corrected (mm)"); self.hlabel.setFixedWidth(self.hlabel.fontMetrics().horizontalAdvance("Corrected (mm)")+3); self.eheight=self._readout(10,True); h.addRow(self.hlabel,self.eheight)
        self.datum_status=self._fixed_status("Encoder not zeroed"); h.addRow(self.datum_status)
        self.rlabel=Q.QLabel("Roll (deg)"); self.plabel=Q.QLabel("Pitch (deg)")
        self.roll_live=self._readout(9,True); self.pitch_live=self._readout(9,True)
        t.addRow(self.rlabel,self.roll_live); t.addRow(self.plabel,self.pitch_live)
        self.idelta=self._fixed_status("IMU not zeroed"); t.addRow(self.idelta)
        self.point_labels={}
        for p in POINTS:
            self.point_labels[p]=Q.QLabel(p); self.point_labels[p].setFixedWidth(self.point_labels[p].fontMetrics().horizontalAdvance("FL meas.")+4); self.heights[p]=self._readout(10)
            g.addRow(self.point_labels[p],self.heights[p])
        self.minimum=self._readout(10); g.addRow("Min. sampled",self.minimum)

        options=Q.QHBoxLayout(); cl.addLayout(options)
        self.span=Q.QComboBox(); self.span.addItems(["10","30","60","120"]); self.span.setCurrentText("30")
        self.freeze=Q.QCheckBox("Freeze plots")
        self.show_est=Q.QCheckBox("Show point estimates")
        self.hscale=Q.QComboBox(); self.hscale.addItems(["Auto","0 to 200 mm","-5 to 30 mm","-1 to 1 mm"])
        self.iscale=Q.QComboBox(); self.iscale.addItems(["Auto","± 0.1°","± 0.5°","± 2°","± 10°"])
        for name,w in (("Time (s)",self.span),("Height scale",self.hscale),("Tilt scale",self.iscale)):
            options.addWidget(Q.QLabel(name)); options.addWidget(w)
        options.addWidget(self.freeze); options.addWidget(self.show_est); options.addStretch()
        self.hplot=Plot("Encoder position / lift","mm",[("Encoder","#3485dc"),("FL","#a45dcb"),("FR","#e39b36"),("RC","#269d76")])
        self.iplot=Plot("Mapped or relative inclination","deg",[("Roll","#d98924"),("Pitch","#229c76")])
        cl.addWidget(self.hplot,1); cl.addWidget(self.iplot,1)
        self.pplot=Plot("Last commanded pressures","mbar",[(f"Valve {i}",color) for i,color in
            enumerate(("#3485dc","#a45dcb","#e39b36","#269d76","#b53d52","#555555"))])
        self.pplot.fixed=(0,6000);cl.addWidget(self.pplot,1);self.pplot.setVisible(self.live)

        for box in (self.span,self.hscale,self.iscale): box.currentIndexChanged.connect(self._plot_options)
        self.show_est.toggled.connect(self._plot_options)
        self._plot_options()
        self.freeze.toggled.connect(lambda _:self._plot_options())

        cg=Q.QGroupBox("Recording and snapshots"); c=Q.QGridLayout(cg); cl.addWidget(cg)
        self.case=Q.QLineEdit(); self.case.setPlaceholderText("Case ID e.g. 100kg-H050-level-up")
        self.role=Q.QComboBox(); self.role.addItems(["Bench / reading","Reference","Independent check"])
        self.log_btn=Q.QPushButton("Start recording"); self.log_btn.clicked.connect(self._log_toggle)
        self.capture_btn=Q.QPushButton("Snapshot (averaged)"); self.capture_btn.clicked.connect(self._capture)
        self.rec_status=self._fixed_status("Not recording")
        c.addWidget(self.log_btn,0,0); c.addWidget(self.rec_status,0,1,1,2)
        c.addWidget(self.role,1,0); c.addWidget(self.case,1,1); c.addWidget(self.capture_btn,1,2)

        rv=Q.QVBoxLayout(review)
        sel=Q.QHBoxLayout(); rv.addLayout(sel)
        sel.addWidget(Q.QLabel("Session"))
        self.session_select=Q.QComboBox(); sel.addWidget(self.session_select,1)
        self.session_select.currentIndexChanged.connect(self._review)
        self.new_capture=Q.QPushButton("New snapshot session"); self.new_capture.clicked.connect(self._new_capture_file); sel.addWidget(self.new_capture)
        self.saved_runs_btn=Q.QPushButton("Open saved runs…")
        self.saved_runs_btn.clicked.connect(lambda:self.pressure._browse_saved_runs())
        rv.addWidget(self.saved_runs_btn)
        self.summary=self._fixed_status("No captures yet"); rv.addWidget(self.summary)
        self.recovery_path=Q.QLineEdit(str(self.recovery)); self.recovery_path.setReadOnly(True)
        rv.addWidget(Q.QLabel("Recovery files (automatically retained)")); rv.addWidget(self.recovery_path)
        buttons=Q.QHBoxLayout(); rv.addLayout(buttons)
        self.save_full=Q.QPushButton("Save full capture CSV"); self.save_full.clicked.connect(lambda:self._export("full"))
        self.save_snap=Q.QPushButton("Save snapshots CSV"); self.save_snap.clicked.connect(lambda:self._export("snapshots"))
        self.save_steps=Q.QPushButton("Save pressure steps CSV"); self.save_steps.clicked.connect(lambda:self._export("steps"))
        self.load_btn=Q.QPushButton("Load reference CSV"); self.load_btn.clicked.connect(self._load_reference)
        for b in (self.save_full,self.save_snap,self.save_steps,self.load_btn): buttons.addWidget(b)
        self.result=Q.QLabel("Checks compare against a saved reference at another location."); self.result.setWordWrap(True); rv.addWidget(self.result)
        self.table=Q.QTableWidget(0,9)
        self.table.setHorizontalHeaderLabels(["Case","Type","Point","Encoder mm","Roll °","Pitch °","Predicted mm","Error mm","Assessment"])
        rv.addWidget(Q.QLabel("Encoder: lift if zeroed, else corrected position. Angles: relative if zeroed, else mapped."))
        self.table.horizontalHeader().setSectionResizeMode(Q.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0,Q.QHeaderView.Stretch)
        self.table.setEditTriggers(Q.QAbstractItemView.NoEditTriggers)
        rv.addWidget(self.table,1)

        health=Q.QHBoxLayout(); outer.addLayout(health)
        self.es=self._fixed_status("Disconnected"); self.istat=self._fixed_status("Disconnected")
        health.addWidget(Q.QLabel("Encoder:")); health.addWidget(self.es,1)
        health.addWidget(Q.QLabel("IMU:")); health.addWidget(self.istat,1)
        self.msg=self._fixed_status("Twin test — disarmed" if self.twin else "Live mode — disarmed" if self.live else "Measurement only — no pressure output."); outer.addWidget(self.msg)
        self.ch.valueChanged.connect(self._reset_encoder_datum)
        self.invert.toggled.connect(self._reset_encoder_datum)
        self.ref.currentIndexChanged.connect(self._reset_encoder_datum)
        self.transport.currentIndexChanged.connect(self._enable_controls)
        self.pressure=PressureTab(self,self.live,self.link_factory)
        self.tabs.insertTab(2,self.pressure,"Pressure Control")
        self.weight=Weight(self)
        self.tabs.addTab(self.weight,"Weight")
        self.weight.live_label=self._fixed_status("")
        # Reserve one line even while the optional scale is disconnected.
        policy=self.weight.live_label.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.weight.live_label.setSizePolicy(policy)
        self.weight.live_label.hide()
        self.pressure.layout().insertWidget(2,self.weight.live_label)
        if self.live:
            bar=Q.QHBoxLayout();outer.addLayout(bar)
            self.live_status=self._fixed_status("Disarmed")
            bar.addWidget(self.live_status,1)
            self.show_pressure=Q.QPushButton("Pressure Control");self.show_pressure.clicked.connect(lambda:self.tabs.setCurrentIndex(2))
            self.global_hold=Q.QPushButton("Hold");self.global_hold.clicked.connect(self.pressure._hold)
            self.global_floor=Q.QPushButton("Return to parked position");self.global_floor.clicked.connect(self.pressure._floor)
            for w in (self.show_pressure,self.global_hold,self.global_floor):bar.addWidget(w)
            self._pressure_status()

    def _pressure_status(self):
        if not self.live or not hasattr(self,"live_status"):return
        p=self.pressure
        status=p.status.text()
        self.live_status.setText(status);self.live_status.setToolTip(status)
        self.live_status.setStyleSheet("font-weight:bold;color:#ad1e1e" if p.armed or p.latched else "")
        self.global_hold.setEnabled(p.hold_btn.isEnabled())
        self.global_floor.setEnabled(p.floor_btn.isEnabled())

    def _encoder_sign(self):
        return -1 if self.invert.isChecked() else 1

    def _clear_plots(self):
        self.hplot.clear(); self.iplot.clear(); self.pplot.clear()

    def _plot_options(self,*_):
        self.hplot.span=self.iplot.span=self.pplot.span=int(self.span.currentText())
        self.hplot.fixed=[None,(0,200),(-5,30),(-1,1)][self.hscale.currentIndex()]
        self.iplot.fixed=[None,(-.1,.1),(-.5,.5),(-2,2),(-10,10)][self.iscale.currentIndex()]
        self.hplot.enabled=[True]+[self.show_est.isChecked() and p!=self.ref.currentText() for p in POINTS]
        self.hplot.update(); self.iplot.update(); self.pplot.update()

    def _ports(self):
        try:
            from serial.tools.list_ports import comports
            ports=[p.device for p in comports()]
        except ImportError:
            ports=[]
        for combo in (self.eport,self.iport):
            selected=combo.currentText()
            combo.clear(); combo.addItems(ports)
            combo.setEditText(selected or (ports[0] if ports else ""))

    def _notice(self,msg):
        self.msg.setText(msg); self.msg.setToolTip(msg)

    def _reset_encoder_datum(self,*_):
        self.ezero=None
        self.eh.clear(); self._clear_plots(); self._plot_options()
        self._notice("Encoder zero cleared; establish parked datum at the selected point.")

    def _apply_mapping(self):
        try:
            mapping=axis_mapping(self.imap.text())
        except ValueError as ex:
            self._notice(str(ex)); return False
        self.mapping=mapping
        self.map_text=",".join((("-" if s<0 else "")+"XYZ"[j]) for j,s in mapping)
        self.imap.setText(self.map_text)
        self.azero=None; self.ah.clear(); self._clear_plots()
        self._notice("Axis mapping applied; zero inclination again.")
        return True

    def _apply_geometry(self):
        try:
            points=geometry({p:[v.text() for v in self.coord[p]] for p in POINTS})
        except ValueError as ex:
            self._notice(str(ex)); return False
        self.points=points; self._clear_plots()
        self.geo_status.setText("Configured")
        self._notice("Geometry applied.")
        return True

    def _settings(self):
        return {"settings_mode":"realistic_twin" if self.realistic_plant else "twin" if self.twin else "physical",
                "transport":self.transport.currentText(), "encoder_port":self.eport.currentText(),
                "encoder_baud":self.ebaud.value(), "host":self.host.text(), "tcp_port":self.tport.value(),
                "channel":self.ch.value(), "sign":str(self._encoder_sign()), "invert":self.invert.isChecked(), "imu_port":self.iport.currentText(),
                "imu_baud":self.ibaud.value(), "axis_mapping":self.map_text,
                "geometry":self.points, "reference":self.ref.currentText(),"window_s":self.window.value(),
                "pressure":self.pressure.get_config()}

    def _save_config(self):
        try:
            self.config.parent.mkdir(parents=True,exist_ok=True)
            self.config.write_text(json.dumps(self._settings(),indent=2),encoding="utf-8")
            self._notice(f"Settings saved: {self.config}")
        except OSError as ex:
            self._notice(f"Settings save failed: {ex}")

    def _load_config(self):
        if not self.config.exists():
            return
        try:
            d=json.loads(self.config.read_text(encoding="utf-8"))
            if not self.twin and d.get("settings_mode") in ("twin","realistic_twin"):
                raise ValueError("Twin settings cannot be loaded for physical operation")
            if self.realistic_plant and d.get("settings_mode")!="realistic_twin":
                raise ValueError("Realistic simulator uses separate settings")
            if self.twin and not self.realistic_plant and d.get("settings_mode")=="realistic_twin":
                raise ValueError("Realistic simulator settings cannot be loaded in the simple twin")
            for w,k in ((self.transport,"transport"),(self.ref,"reference")):
                if k in d: w.setCurrentText(str(d[k]))
            for w,k in ((self.eport,"encoder_port"),(self.iport,"imu_port")):
                if k in d: w.setEditText(str(d[k]))
            for w,k in ((self.ebaud,"encoder_baud"),(self.ibaud,"imu_baud"),(self.tport,"tcp_port"),
                        (self.ch,"channel"),(self.window,"window_s")):
                if k in d: w.setValue(d[k])
            self.invert.setChecked(bool(d.get("invert",str(d.get("sign","-1" if self.live else "+1"))=="-1")))
            if "host" in d: self.host.setText(str(d["host"]))
            if "axis_mapping" in d:
                self.imap.setText(str(d["axis_mapping"]))
                if not self._apply_mapping(): raise ValueError("Invalid IMU axis mapping")
            if d.get("geometry") is not None:
                g=geometry(d["geometry"])
                for p,coords in g.items():
                    for w,val in zip(self.coord[p],coords): w.setText(str(val))
                self._apply_geometry()
            self.pressure.load_config(d.get("pressure"))
            # Do not mistake an enumerated default port for a saved setting.
            self.saved_sensor_ports=(
                not self.twin and self.transport.currentText()=="Serial" and
                all(isinstance(d.get(k),str) and d[k].strip()
                    for k in ("encoder_port","imu_port")))
            self._notice("Settings loaded (datums intentionally not restored).")
        except (OSError,ValueError,TypeError,KeyError) as ex:
            self._notice(f"Settings not fully loaded: {ex}")

    def open_startup_sensor_dialog(self):
        """Called once by the application entry point, after the main window is shown."""
        if self.twin or not self.saved_sensor_ports or self.pressure.armed or self.recording:
            return None
        if self.startup_dialog is None:
            self.startup_dialog=StartupSensorsDialog(self)
        self.startup_dialog.open()
        return self.startup_dialog

    def _setup_twin(self):
        # Keep simulated axes and reference consistent with the test plant.
        self.ref.setCurrentText("FL")
        self.invert.setChecked(True)
        self.imap.setText("X,Y,Z")
        self._apply_mapping()
        self.pressure.ip.setText(self.twin_ip or "offline")
        if not self.config.exists() and not self.realistic_plant:
            self.window.setValue(.5)
            for k,v in {"step":250,"cycles":1,"dwell":1,"timeout":10,"slew":6000,"travel_slew":6000,"discovery_slew":500}.items():
                self.pressure.inputs[k].setValue(v)
        # Parked simulation starts with known zero datums and full history.
        self.ezero=0.
        self.azero=gravity_up((0.,0.,0.),self.mapping)
        now=time.monotonic()
        for i in range(0,int(self.window.value()*20)+3):
            self._simulated_sample(now - (int(self.window.value()*20)+2-i)*.05)
        self._notice("Simulated parked datums ready. No physical sensors connected.")

    def _simulated_sample(self,now):
        if self.realistic_plant is not None:
            self.realistic_plant.payload=self.pressure.payload.value()
            enc,angle,accel,gyro=self.realistic_plant.frames(self.pressure.sent,now,self.ch.value())
        else:
            enc,angle,accel,gyro=frames(self.pressure.sent,now,self.ch.value())
        if enc is not None:
            self.eh.add(now,enc)
            self.last_millis=enc.millis
        if angle is not None:
            self.ah.add(now,angle)
            self.acc.add(now,accel)
            self.gyro.add(now,gyro)

    def _connect(self,kind):
        if self.twin:
            return
        attr="enc" if kind=="encoder" else "imu"
        if getattr(self,attr) is not None:
            self._disconnect(kind)
            return
        try:
            port=self.iport if kind=="imu" else self.eport
            reader=self.weight.reader
            if reader and reader.is_alive() and (kind=="imu" or self.transport.currentText()=="Serial") and reader.port.casefold()==port.currentText().strip().casefold():
                raise ValueError("Port in use by scale")
            if kind=="encoder":
                if (self.transport.currentText()=="Serial" and self.imu is not None
                        and self.eport.currentText().strip().casefold()==self.iport.currentText().strip().casefold()):
                    raise ValueError("Select different serial ports")
                if self.transport.currentText()=="TCP":
                    stream=TcpInput(self.host.text().strip(),self.tport.value())
                else:
                    stream=SerialInput(self.eport.currentText().strip(),self.ebaud.value())
                self.ep=EncoderParser(); self.last_millis=None; self.eh.clear(); self.ezero=None
            else:
                if (self.enc is not None and self.transport.currentText()=="Serial"
                        and self.iport.currentText().strip().casefold()==self.eport.currentText().strip().casefold()):
                    raise ValueError("Select different serial ports")
                stream=SerialInput(self.iport.currentText().strip(),self.ibaud.value())
                self.ip=WitParser(); self.ah.clear(); self.acc.clear(); self.gyro.clear(); self.azero=None
            setattr(self,attr,stream)
            self._clear_plots()
            self.last_error[kind]=""
            self._notice(f"{kind.title()} connected; waiting for valid data.")
        except Exception as ex:
            self.last_error[kind]=str(ex)
            self._notice(f"{kind.title()} connection failed: {ex}")
        self._enable_controls()

    def _disconnect(self,kind,error=""):
        attr="enc" if kind=="encoder" else "imu"
        s=getattr(self,attr)
        if s is not None:
            try: s.close()
            except Exception: pass
        setattr(self,attr,None)
        if kind=="encoder":
            self.eh.clear(); self.ezero=None; self.last_millis=None
        else:
            self.ah.clear(); self.acc.clear(); self.gyro.clear(); self.azero=None
        self._clear_plots()
        if self.recording and not (self.pressure and self.pressure.armed):
            self._stop_log()
        self.last_error[kind]=error
        if error: self._notice(f"{kind.title()} disconnected: {error}")
        self._enable_controls()

    def _enable_controls(self,*_):
        logging=self.recording is not None
        armed=bool(self.pressure and self.pressure.armed)
        locked=logging or armed
        serial=self.transport.currentText()=="Serial"
        for w,visible in ((self.eport,serial),(self.ebaud,serial),(self.host,not serial),(self.tport,not serial)):
            w.setVisible(visible)
            self.eform.labelForField(w).setVisible(visible)
        for w in (self.transport,self.ch,self.invert,self.ref,self.imap,self.apply_map,
                  self.apply_geo,self.window,self.zero_both,self.ezero_btn,self.izero_btn,self.refresh,self.ebtn,self.ibtn,self.new_capture,self.load_btn):
            w.setEnabled(not locked)
        for fields in self.coord.values():
            for w in fields: w.setEnabled(not locked)
        self.transport.setEnabled(self.enc is None and not locked)
        for w in (self.eport,self.ebaud): w.setEnabled(self.enc is None and serial and not locked)
        for w in (self.host,self.tport): w.setEnabled(self.enc is None and not serial and not locked)
        for w in (self.iport,self.ibaud): w.setEnabled(self.imu is None and not locked)
        self.ebtn.setText("Disconnect encoder" if self.enc else "Connect encoder")
        self.ibtn.setText("Disconnect IMU" if self.imu else "Connect IMU")
        self.prec.setEnabled(self.enc is not None and not locked)
        if self.twin:
            for w in (self.transport,self.eport,self.ebaud,self.host,self.tport,self.ch,
                      self.invert,self.ref,self.imap,self.apply_map,self.refresh,self.ebtn,
                      self.ibtn,self.iport,self.ibaud,self.prec):
                w.setEnabled(False)
            self.ebtn.setText("Simulated encoder"); self.ibtn.setText("Simulated IMU")
        self.log_btn.setText("Recording automatically" if armed else "Stop recording" if logging else "Start recording")
        self.log_btn.setEnabled(not armed)
        # Review is read-only while armed; individual exports follow the
        # same nonmoving-state guard as Save test CSVs.
        self._refresh_review_exports()
        if self.pressure:
            self.pressure._update_save_button()
            if self.pressure.run_browser and self.pressure.run_browser.isVisible():
                self.pressure.run_browser.update_controls()

    def _can_review_export(self):
        if self.pressure and self.pressure.armed:
            return self.pressure._can_export_copies()
        return self.recording is None

    def _refresh_review_exports(self):
        rec=self._selected_session()
        allowed=self._can_review_export()
        for button,path in ((self.save_full,rec.stream_path if rec else None),
                            (self.save_snap,rec.snapshot_path if rec else None),
                            (self.save_steps,rec.steps_path if rec else None)):
            button.setEnabled(bool(allowed and path is not None and path.is_file()))
            button.setToolTip("" if allowed else "Available when the test is paused or recording has stopped.")

    def _configure_encoder(self):
        try:
            if self.enc is not None:
                self.enc.configure_encoder()
                self._notice("Requested precision 2 decimal places and 50 ms interval.")
        except Exception as ex:
            self._notice(f"Encoder configuration failed: {ex}")

    def _poll(self):
        if self.twin:
            self._simulated_sample(time.monotonic())
            return
        if self.enc:
            try:
                for frame in self.ep.feed(self.enc.read()):
                    t=time.monotonic()
                    if self.last_millis is not None and (frame.millis-self.last_millis)%2**32 > 2**31:
                        self.ezero=None; self.eh.clear(); self._clear_plots()
                        if self.recording and not self.pressure.armed: self._stop_log()
                        self._notice("Encoder timestamp reset detected; recording stopped; zero again.")
                    self.last_millis=frame.millis
                    self.eh.add(t,frame)
            except Exception as ex:
                self._disconnect("encoder",str(ex))
        if self.imu:
            try:
                for frame in self.ip.feed(self.imu.read()):
                    {"angle":self.ah,"accel":self.acc,"gyro":self.gyro}[frame.kind].add(time.monotonic(),frame.values)
            except Exception as ex:
                self._disconnect("imu",str(ex))

    def _windows(self,now):
        secs=self.window.value()
        el,il=self.eh.latest(now),self.ah.latest(now)
        if el and il and abs(el.time-il.time)<=SKEW_S:
            end=min(el.time,il.time)
            return self.eh.window(now,secs,end),self.ah.window(now,secs,end)
        return self.eh.window(now,secs),self.ah.window(now,secs)

    def _zero(self,enc,imu):
        now=time.monotonic()
        ew,aw=self._windows(now)
        try:
            ez,az=self.ezero,self.azero
            if enc and imu:
                el,il=self.eh.latest(now),self.ah.latest(now)
                if not el or not il or abs(el.time-il.time)>SKEW_S:
                    raise ValueError("Wait for synchronised fresh encoder and IMU readings")
            if enc:
                if not ew: raise ValueError("Wait for a full stationary encoder window")
                ez,span=encoder_window(ew,self.ch.value())
                if span>0.2: raise ValueError("Encoder moving (>0.2 mm variation)")
            if imu:
                if not aw: raise ValueError("Wait for a full stationary IMU window")
                az,span=attitude_window(aw,self.mapping)
                if span>0.05: raise ValueError("IMU moving (>0.05 deg variation)")
            self.ezero,self.azero=ez,az
            self._clear_plots()
            self._notice("Software datum established. Hardware counters unchanged.")
        except ValueError as ex:
            self._notice(str(ex))

    def _geometry_text(self):
        return json.dumps(self.points, sort_keys=True, separators=(",",":")) if self.points else ""

    def _row(self,now,averaged=False):
        row={k:"" for k in FIELDS}
        row.update(utc=utc(),case_id=self.case.text().strip(),reference=self.ref.currentText(),
                   measurement_source="simulated" if self.twin else "physical",
                   output_mode=("realistic_simulator:"+self.realistic_plant.scenario if self.realistic_plant else "twin_easyip" if self.twin_ip else "twin_offline") if self.twin else ("live" if self.live else "measurement_only"),
                   test_endpoint=(self.twin_ip or "offline") if self.twin else (self.pressure.ip.text() if self.live else ""),
                   encoder_channel=self.ch.value(),encoder_sign=self._encoder_sign(),
                   axis_map=self.map_text,geometry=self._geometry_text())
        el,il=self.eh.latest(now),self.ah.latest(now)
        ew,aw=self._windows(now)
        sync=bool(el and il and abs(el.time-il.time)<=SKEW_S)
        eraw=up=None
        if el and (not averaged or ew):
            eraw,span=encoder_window(ew,self.ch.value()) if averaged else (el.value.positions[self.ch.value()],None)
            row.update(encoder_raw_mm=eraw,encoder_millis=el.value.millis,
                encoder_host_s=el.time,encoder_span_mm=span if span is not None else "")
            if self.ezero is not None:
                row.update(encoder_zero_mm=self.ezero,
                           encoder_height_mm=(eraw-self.ezero)*self._encoder_sign())
        if il and (not averaged or aw):
            up,span=attitude_window(aw,self.mapping) if averaged else (gravity_up(il.value,self.mapping),None)
            r,p=tilt(up)
            row.update(imu_host_s=il.time,imu_roll_raw_deg=il.value[0],imu_pitch_raw_deg=il.value[1],
                       imu_yaw_raw_deg=il.value[2],roll_deg=r,pitch_deg=p,
                       tilt_span_deg=span if span is not None else "")
            if self.azero is not None:
                zr,zp=tilt(self.azero)
                row.update(zero_roll_deg=zr,zero_pitch_deg=zp,
                           roll_delta_deg=circular_difference(r,zr),pitch_delta_deg=circular_difference(p,zp))
        for h,names in ((self.acc,["accel_x_g","accel_y_g","accel_z_g"]),
                        (self.gyro,["gyro_x_dps","gyro_y_dps","gyro_z_dps"])):
            s=h.latest(now)
            if s: row.update(zip(names,s.value))
        if sync: row["skew_s"]=abs(el.time-il.time)
        if (sync and self.points and up is not None and self.azero is not None
                and row["encoder_height_mm"]!=""):
            heights=predict(row["encoder_height_mm"],row["reference"],self.points,up,self.azero)
            row.update({"height_"+p+"_mm":h for p,h in heights.items()})
            row["min_sampled_lift_mm"]=min(heights.values())
        if averaged:
            row["window_s"]=self.window.value()
            eok=row["encoder_span_mm"]!="" and row["encoder_span_mm"]<=0.2
            aok=row["tilt_span_deg"]!="" and row["tilt_span_deg"]<=0.05
            row["stable"]=bool(sync and eok and aok)
        return row

    def _status(self,kind,h,parser,now):
        if self.twin:
            return "SIMULATED | " + ("fresh" if h.latest(now) else "stale")
        conn=self.enc if kind=="encoder" else self.imu
        if conn is None: return "Disconnected" + (": "+self.last_error[kind] if self.last_error[kind] else "")
        state="Receiving" if h.latest(now) else "No fresh data"
        return f"{state} | {h.rate(now):.1f} frames/s | {parser.errors} decode errors"

    def _tick(self):
        self._poll()
        now=time.monotonic()
        row=self._row(now)
        for label,kind,history,parser in ((self.es,"encoder",self.eh,self.ep),(self.istat,"imu",self.ah,self.ip)):
            status=self._status(kind,history,parser,now)
            label.setText(status); label.setToolTip(status)
        raw=row["encoder_raw_mm"]
        corrected=raw*self._encoder_sign() if raw!="" else ""
        h=row["encoder_height_mm"] if self.ezero is not None else corrected
        r=row["roll_delta_deg"] if self.azero is not None else row["roll_deg"]
        p=row["pitch_delta_deg"] if self.azero is not None else row["pitch_deg"]
        def signed(v,n=2): return "—" if v=="" or v is None else f"{v:+.{n}f}"
        self.eraw.setText(signed(raw)); self.esigned.setText(signed(corrected))
        self.eheight.setText(signed(h)); self.hlabel.setText("Lift (mm)" if self.ezero is not None else "Corrected (mm)")
        self.datum_status.setText("Parked datum set" if self.ezero is not None else "Encoder not zeroed")
        self.iraw.setText(" / ".join(signed(row[k],3) for k in ("imu_roll_raw_deg","imu_pitch_raw_deg","imu_yaw_raw_deg")))
        self.itilt.setText(" / ".join(signed(row[k],3) for k in ("roll_deg","pitch_deg")))
        self.roll_live.setText(signed(r,3)); self.pitch_live.setText(signed(p,3))
        self.idelta.setText("Relative to datum" if self.azero is not None else "Mapped (not zeroed)")
        for point,label in self.heights.items():
            v=row["height_"+point+"_mm"]
            measured=point==row["reference"]
            if measured and v=="": v=row["encoder_height_mm"]
            self.point_labels[point].setText(point+(" meas." if measured else " est."))
            label.setText(signed(v))
        self.minimum.setText(signed(row["min_sampled_lift_mm"]))
        avg=self._row(now,True)
        self.weight.update_sample(now,avg)
        self.stability.setText("Stable (both sensors)" if avg["stable"] else "Waiting / moving")
        if self.startup_dialog is not None and self.startup_dialog.isVisible():
            self.startup_dialog.refresh(now,row,avg)
        row.update(self.pressure.meta(now))
        if self.pressure.armed:
            c=self.pressure.controller
            if self.points is not None and r!="" and p!="":
                row["estimated_level_span_mm"]=level_span(r,p,self.points,c.cfg.target_roll,c.cfg.target_pitch)
            else:row["estimated_level_span_mm"]=""
            if c.mode=="distance":
                target=row["pressure_target_height_mm"]
                row["distance_height_error_mm"]=row["encoder_height_mm"]-target if row["encoder_height_mm"]!="" and target!="" else ""
            if c.mode=="dtop" and c.action=="dtop_point":
                hs=[row.get("height_"+pt+"_mm","") for pt in ("FL","FR","RC")]
                if all(v!="" for v in hs):
                    mean=sum(hs)/3
                    row.update(dtop_fl_mm=hs[0],dtop_fr_mm=hs[1],dtop_rc_mm=hs[2],
                               dtop_mean_height_mm=mean,dtop_mean_error_mm=mean-row["pressure_target_height_mm"],
                               dtop_min_height_mm=min(hs),dtop_spread_mm=max(hs)-min(hs))
            lift=row.get("encoder_height_mm","")
            row["encoder_contact_status"]="unknown / stale" if lift=="" else "near limit / unverified" if lift>=self.pressure.controller.contact_ceiling else "within configured range"
        if self.recording:
            # Use arrival identities, not host timestamps: successive
            # serial frames can have identical timestamps. Keep freshness
            # checks and the CSV timestamps themselves unchanged.
            stamp=(self.eh.sequence if row["encoder_host_s"]!="" else "",
                   self.ah.sequence if row["imu_host_s"]!="" else "")
            # Include one blank row on loss of freshness; do not repeat stale samples.
            if stamp!=self.last_log and (stamp!=("","") or self.last_log is not None):
                self.last_log=stamp; row["kind"]="stream"
                row["stable"]=avg["stable"]
                row["window_s"]=avg["window_s"];row["encoder_span_mm"]=avg["encoder_span_mm"];row["tilt_span_deg"]=avg["tilt_span_deg"]
                try:
                    self.recording.append(row)
                except (OSError,ValueError) as ex:
                    self.pressure.storage_fault(ex)
                    self._stop_log(); self._notice(f"CSV write failed: {ex}")
            if self.recording:
                elapsed=int(now-self.record_start)
                self.rec_status.setText(f"Recording   {elapsed//60:02d}:{elapsed%60:02d}   {self.recording.samples:,} rows   {self.recording.snapshots:,} snapshots")

        if not self.freeze.isChecked() and now-self.last_plot>=.075:
            self.last_plot=now
            def val(x):return None if x=="" else x
            estimates=[val(row["height_"+pt+"_mm"]) for pt in POINTS]
            self.hplot.add(now,[val(h)]+estimates)
            self.iplot.add(now,[val(r),val(p)])
            self.pplot.add(now,[row[f"command_mbar_{i}"] if row.get(f"command_mbar_{i}","")!="" else None for i in range(6)])
        self.pressure.tick(now,row,avg)
        self._pressure_status()
        if self.tabs.currentIndex()==3:
            rec=self._selected_session()
            # Do not rebuild the table repeatedly during movement. Refresh
            # newly recorded events at a pause, and on entry/session selection.
            if rec and self._can_review_export() and self._reviewed_counts!=(rec,rec.snapshots,rec.steps):
                self._review()
            else:
                self._refresh_review_exports()
            if rec is not None and rec is self.recording:
                elapsed=int(now-self.record_start)
                self.summary.setText(f"{rec.samples:,} stream rows | {rec.snapshots:,} snapshots | {rec.steps:,} pressure events | Recording: {elapsed} s")

    def _restore_sessions(self):
        if not self.recovery.is_dir(): return
        try:
            for folder in sorted(self.recovery.iterdir()):
                if folder.is_dir() and ((folder/"full.csv").is_file() or (folder/"snapshots.csv").is_file() or (folder/"pressure_steps.csv").is_file()):
                    rec=Recording(folder,FIELDS)
                    try: rec.restore_stats()
                    except (OSError,ValueError,csv.Error) as ex:
                        self._notice(f"Could not read recovery session {folder.name}: {ex}")
                    self.sessions.append(rec); self.session_select.addItem(folder.name)
        except OSError as ex:
            self._notice(f"Recovery folder unavailable: {ex}")
        if self.sessions: self.session_select.setCurrentIndex(len(self.sessions)-1)

    def _selected_session(self):
        idx=self.session_select.currentIndex()
        return self.sessions[idx] if 0<=idx<len(self.sessions) else None

    def _create_session(self):
        rec=Recording.create(self.recovery,FIELDS)
        self.sessions.append(rec); self.current=rec
        self.session_select.addItem(rec.directory.name)
        self.session_select.setCurrentIndex(len(self.sessions)-1)
        return rec

    def _new_capture_file(self):
        if self.recording: return
        self.current=None
        self._notice("Next snapshot starts a new session. Previous captures and references retained.")

    def _append_capture(self,row):
        rec=self.current or self._create_session()
        rec.snapshot(row)
        self.session_select.setCurrentIndex(self.sessions.index(rec))
        self._review()
        return True

    def _review(self,*_):
        rec=self._selected_session()
        self.table.setRowCount(0)
        self._reviewed_counts=(rec,rec.snapshots,rec.steps) if rec else None
        if not rec:
            self.summary.setText("No captures yet")
        else:
            duration="—"
            if rec.first_utc and rec.last_utc:
                try:
                    seconds=(datetime.fromisoformat(rec.last_utc)-datetime.fromisoformat(rec.first_utc)).total_seconds()
                    duration=f"{max(0,seconds):.1f} s"
                except ValueError: pass
            self.summary.setText(f"{rec.samples:,} stream rows | {rec.snapshots:,} snapshots | {rec.steps:,} pressure events | Duration: {duration}")
            try:
                rows=rec.read_snapshots()+rec.read_steps()
                for row in rows:
                    def number(key):
                        try:return f"{float(row.get(key,'')):+.2f}"
                        except (ValueError,TypeError):return "—"
                    lift=number("encoder_height_mm")
                    if lift=="—":
                        try: lift=f"{float(row['encoder_raw_mm'])*int(row['encoder_sign']):+.2f}"
                        except (KeyError,ValueError,TypeError): pass
                    roll=number("roll_delta_deg") if row.get("roll_delta_deg") not in ("",None) else number("roll_deg")
                    pitch=number("pitch_delta_deg") if row.get("pitch_delta_deg") not in ("",None) else number("pitch_deg")
                    values=[row.get("case_id",""),row.get("kind",""),row.get("reference",""),
                            lift,roll,pitch,
                            number("reference_prediction_mm"),number("validation_error_mm"),row.get("assessment","") or row.get("pressure_status","")]
                    n=self.table.rowCount(); self.table.insertRow(n)
                    for j,v in enumerate(values):self.table.setItem(n,j,Q.QTableWidgetItem(v or ""))
            except (OSError,csv.Error) as ex:
                self._notice(f"Snapshot review failed: {ex}")
        self._enable_controls()

    def _export(self,kind):
        rec=self._selected_session()
        if rec is None or not self._can_review_export():return
        try:
            default=str(default_capture_dir()/(rec.export_name()+"_"+kind+".csv"))
        except (OSError,ValueError,csv.Error) as ex:
            self._notice(f"Cannot read test metadata for export: {ex}");return
        path,_=Q.QFileDialog.getSaveFileName(self,"Save "+kind+" CSV",default,"CSV (*.csv)",
                                          options=Q.QFileDialog.DontUseNativeDialog)
        if not path:return
        # The dialog dispatches timers. Recheck both selection and the
        # nonmoving-state guard before copying, without altering the run.
        if rec is not self._selected_session() or not self._can_review_export():
            self._notice("Test state or session changed; wait for a pause and save again.")
            self._refresh_review_exports()
            return
        if not Path(path).suffix:path+=".csv"
        try:
            rec.export(kind,path,allow_active=self.pressure.armed and rec is self.recording)
            self._notice(f"Saved {path} (recovery copy retained)")
        except (OSError,ValueError) as ex:self._notice(f"Export failed: {ex}")

    def _capture(self):
        now=time.monotonic()
        row=self._row(now,True);row.update(self.pressure.meta(now))
        role=self.role.currentIndex(); cid=row["case_id"]
        if row["encoder_raw_mm"]=="" and row["roll_deg"]=="":
            self._notice("No complete sensor averaging window."); return
        try:
            if role:
                if not cid: raise ValueError("Enter a unique case ID for the same physical pose")
                if not row["stable"] or row["min_sampled_lift_mm"]=="":
                    raise ValueError("Reference/check needs both fresh, stable sensors, datums and geometry")
                if role==1:
                    if cid in self.baselines:
                        raise ValueError("Reference already exists; use another case ID")
                    row["kind"]="reference"
                else:
                    if cid not in self.baselines: raise ValueError("Capture or load the matching reference first")
                    pred,err,assessment=comparison(self.baselines[cid],row)
                    answer=Q.QMessageBox.question(self,"Independent check",
                        "Confirm independently measured at another location, with the same payload, physical pose and parked datum. Similar inclination alone does not prove equal heave.",
                        Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)
                    if answer!=Q.QMessageBox.Yes: return
                    row.update(kind="check",reference_prediction_mm=pred,validation_error_mm=err,assessment=assessment)
            else:
                row["kind"]="reading"
            if not self._append_capture(row): return
            if role==1:
                self.baselines[cid]=row.copy()
                self.result.setText(f"Latest reference: {cid} recorded at {row['reference']}")
            elif role==2:
                self.result.setText(f"Latest check: {cid}: {assessment}; measured − predicted = {err:+.2f} mm")
            self._notice(self.result.text() if role else f"Snapshot recorded: {self.current.directory.name}; export in Review & Save.")
        except (OSError,ValueError,KeyError) as ex:
            self._notice(f"Capture not saved: {ex}")

    def _load_reference(self):
        path,_=Q.QFileDialog.getOpenFileName(self,"Load reference CSV","","CSV (*.csv)")
        if not path:return
        try:
            new={}
            with open(path,newline="",encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    if row.get("kind")!="reference":continue
                    if (row.get("measurement_source")=="simulated") != self.twin:
                        raise ValueError("Simulated and physical references cannot be mixed")
                    cid=row["case_id"]
                    if not cid or cid in new or cid in self.baselines:
                        raise ValueError(f"Duplicate or empty reference ID: {cid}")
                    if row["reference"] not in POINTS or row["stable"].lower() not in ("true","1"):
                        raise ValueError("Invalid reference row")
                    for k in ["height_"+p+"_mm" for p in POINTS]+["roll_deg","pitch_deg","zero_roll_deg","zero_pitch_deg"]:
                        import math
                        if not math.isfinite(float(row[k])): raise ValueError("Invalid reference value")
                    new[cid]=row
            if not new: raise ValueError("No reference rows found")
            self.baselines.update(new)
            self._notice(f"Loaded {len(new)} reference(s) from {path}")
        except (OSError,ValueError,KeyError) as ex:
            self._notice(f"Reference load failed: {ex}")

    def _log_toggle(self):
        if self.pressure and self.pressure.armed:return
        if self.recording:
            self._stop_log(); self._notice("Recording stopped. Export CSVs in Review & Save."); return
        if not (self.eh.latest(time.monotonic()) or self.ah.latest(time.monotonic())):
            self._notice("Connect at least one sensor and wait for fresh data."); return
        try:
            rec=self._create_session()
            rec.start()
            self.recording=rec
            self.last_log=None
            self.record_start=time.monotonic()
            self._notice("Recording to recovery CSV. Plot freeze does not pause capture.")
        except OSError as ex:
            self._notice(f"Cannot start recording: {ex}")
        self._enable_controls()

    def _stop_log(self):
        rec=self.recording
        self.recording=None
        if rec:
            try: rec.stop()
            except OSError as ex: self._notice(f"Log close failed: {ex}")
            self.rec_status.setText(f"Stopped   {rec.samples:,} rows   {rec.snapshots:,} snapshots")
        self._review()

    def closeEvent(self,event):
        if self.pressure and not self.pressure._disarm(closing=True):
            event.ignore();return
        self.weight.stop()
        self.timer.stop(); self._stop_log()
        self._disconnect("encoder"); self._disconnect("imu")
        event.accept()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,help="Settings path (twin uses a separate _twin file)")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--live",action="store_true",help="Enable ground-loading direct pressure output (explicit arm still required)")
    mode.add_argument("--twin",action="store_true",help="Simulate encoder/IMU; exercise pressure workflows without hardware")
    parser.add_argument("--twin-ip",help="Explicit EasyIP emulator IPv4 address; without this --twin is offline")
    parser.add_argument("--usb-scale",action="store_true",help="Use a real XIAO USB scale with offline --twin; platform and motion sensors remain simulated")
    parser.add_argument("--realistic",action="store_true",help="Use the data-informed offline simulator, with real timing settings")
    parser.add_argument("--scenario",choices=tuple(SCENARIOS),help="Realistic simulator scenario (default nominal)")
    args=parser.parse_args()
    if args.usb_scale and (not args.twin or args.live or args.twin_ip is not None):
        parser.error("--usb-scale requires offline --twin, without --twin-ip")
    if (args.realistic or args.scenario is not None) and (not args.twin or args.live or args.twin_ip is not None):
        parser.error("--realistic/--scenario requires offline --twin, without --twin-ip")
    realistic=(args.scenario or "nominal") if (args.realistic or args.scenario is not None) else None
    if args.twin_ip is not None:
        if not args.twin:parser.error("--twin-ip requires --twin")
        try:args.twin_ip=validate_twin_ip(args.twin_ip)
        except ValueError as ex:parser.error(str(ex))
    config=args.config or (DEFAULT_REALISTIC_CONFIG if realistic else DEFAULT_TWIN_CONFIG if args.twin else DEFAULT_CONFIG)
    if args.twin and args.config is not None:
        config=config.with_name(config.stem+("_realistic_twin" if realistic else "_twin")+config.suffix)
    app=Q.QApplication(sys.argv[:1])
    w=Tester(config,live=args.live,twin=args.twin,twin_ip=args.twin_ip,realistic=realistic,usb_scale=args.usb_scale)
    if args.twin:w.tabs.setCurrentIndex(2)
    w.show()
    w.open_startup_sensor_dialog()
    return app.exec_()
