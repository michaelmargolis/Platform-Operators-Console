"""Qt front-end for the direct-pressure engineering tester."""
from pathlib import Path
from dataclasses import replace
import time
from PyQt5 import QtCore, QtGui, QtWidgets as Q
from .pressure import Controller, Settings, Sample, FL, ZERO, corrected_manual, slew, interpolate_pressure
from .festo_link import DEFAULT_IP, FestoLink
from .distance import level_span, read_calibration, calibration_source_allowed
from .saved_runs import default_capture_dir, inspect_csv
from .saved_runs_ui import SavedRunsDialog
from .dtop_ui import DtopPage, DTOP_FIELDS, event_fields

PRESSURE_FIELDS = [
    "payload_kg","pressure_mode","pressure_state","pressure_action","pressure_cycle",
    "pressure_direction","pressure_nominal_mbar","pressure_level","pressure_target_height_mm",
    "pressure_status","settle_s","level_s","contact_endpoint_mm","contact_endpoint_reason",
    "highest_test_mm","contact_range_ceiling_mm","plate_thickness_mm","seated_contact_mm",
    "level_target_roll_deg","level_target_pitch_deg","encoder_contact_status","initial_height_mm","initial_roll_deg",
    "initial_pitch_deg","pressure_result_reason",
] + [f"{prefix}_{i}" for prefix in ("command_mbar","read_mbar","goal_mbar","initial_mbar") for i in range(6)] + [
    f"manual_{pt}_{field}" for pt in ("FL","FR","RC") for field in
    ("top_mm","contact_mm","lift_mm","minus_encoder_or_estimate_mm")
] + ["manual_FR_minus_FL_mm","manual_RC_minus_FL_mm","manual_FL_reference_source",
     "parked_contact_mm","estimated_level_span_mm","manual_or_encoder_span_mm",
     "distance_height_error_mm","distance_height_tol_mm","distance_level_tol_mm","level_spread_tol_mm","level_approach_tol_mm",
     "distance_adjustment_count","distance_seed_source","pressure_test_run","calibration_run","calibration_source"] + [f"distance_seed_mbar_{i}" for i in range(6)] + DTOP_FIELDS


def sample(row):
    if row["skew_s"]=="":
        return None
    try:
        hs=tuple(float(row["height_"+k+"_mm"]) for k in ("FL","FR","RC")) if all(row.get("height_"+k+"_mm","")!="" for k in ("FL","FR","RC")) else ()
        return Sample(float(row["encoder_height_mm"]),float(row["roll_delta_deg"]),
                      float(row["pitch_delta_deg"]),bool(row["stable"]),hs)
    except (ValueError,TypeError):
        return None


class BoldTabBar(Q.QTabBar):
    """Reserve space for the selected font even when a tab is inactive."""

    def tabSizeHint(self,index):
        size=super().tabSizeHint(index)
        font=QtGui.QFont(self.font()); font.setBold(True)
        # QSS padding is 12 px on each side; allow more space for native
        # style/font rounding. Measure the displayed mnemonic text (&& -> &).
        text_width=QtGui.QFontMetrics(font).size(QtCore.Qt.TextShowMnemonic,self.tabText(index)).width()
        size.setWidth(max(size.width(),text_width+36))
        return size

    def minimumTabSizeHint(self,index):
        # Scroll if the window is narrow; don't squeeze the bold label.
        return self.tabSizeHint(index)


class BoldTabWidget(Q.QTabWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setTabBar(BoldTabBar(self))
        self.setElideMode(QtCore.Qt.ElideNone)
        self.setUsesScrollButtons(True)


class PressureTab(Q.QWidget):
    def __init__(self,owner,live=False,link_factory=FestoLink):
        super().__init__()
        self.owner=owner
        self.live=live
        self.twin=owner.twin
        self.link_factory=link_factory
        self.link=None
        self.controller=None
        self.latched=False
        self.safety_ack=False
        self.sent=ZERO
        self.last_tx=0.
        self.last_actual=None
        self.recorded_level=None
        self.loaded_path=None
        self.loaded_calibration=None
        self.calibration_directory=default_capture_dir()
        self.run_browser=None
        self.level_rows={}
        self.level_targets=[]
        self._build()

    @property
    def armed(self): return self.link is not None

    def _spin(self,lo,hi,default,decimals=0):
        if decimals:
            w=Q.QDoubleSpinBox(); w.setDecimals(decimals)
        else:w=Q.QSpinBox()
        w.setRange(lo,hi);w.setValue(default)
        return w

    def _build(self):
        layout=Q.QVBoxLayout(self)
        layout.setContentsMargins(8,6,8,6);layout.setSpacing(4)
        head=Q.QHBoxLayout();layout.addLayout(head)
        head.addWidget(Q.QLabel("Twin endpoint" if self.twin else "Festo IP"))
        self.ip=Q.QLineEdit((self.owner.twin_ip or "offline") if self.twin else DEFAULT_IP)
        head.addWidget(self.ip)
        head.addWidget(Q.QLabel("Payload (kg)"));self.payload=self._spin(0,1000,0,1);head.addWidget(self.payload)
        self.arm_btn=Q.QPushButton("Arm");self.arm_btn.clicked.connect(self._arm);head.addWidget(self.arm_btn)
        self.disarm_btn=Q.QPushButton("Disarm / Stop TX");self.disarm_btn.clicked.connect(self._disarm);head.addWidget(self.disarm_btn)
        self.status=Q.QLabel("TWIN — Disarmed" if self.twin else "Disarmed" if self.live else "Measurement only — launch with --live for valve output")
        self.status.setWordWrap(True);layout.addWidget(self.status)
        config_row=Q.QHBoxLayout();layout.addLayout(config_row)
        self.config_btn=Q.QPushButton("Test parameters…");self.config_btn.clicked.connect(self._show_settings)
        config_row.addWidget(self.config_btn)
        self.config_summary=self.owner._fixed_status("");config_row.addWidget(self.config_summary,1)
        self.config_dialog=Q.QDialog(self);self.config_dialog.setWindowTitle("Pressure test parameters")
        dl=Q.QVBoxLayout(self.config_dialog)
        self.config_box=Q.QGroupBox("Ground-loading — channel 5 = FL, channel 0 = FR")
        dl.addWidget(self.config_box)
        br=Q.QHBoxLayout();dl.addLayout(br)
        save=Q.QPushButton("Save settings");save.clicked.connect(self.owner._save_config);br.addWidget(save)
        close=Q.QPushButton("Done");close.clicked.connect(self.config_dialog.accept);br.addWidget(close)
        # Same settings, validation and storage keys; only their placement changes.
        self.config_tabs=BoldTabWidget()
        box_layout=Q.QVBoxLayout(self.config_box)
        box_layout.addWidget(self.config_tabs)
        groups=(("General",{"ceiling","step","slew","travel_slew","dwell","timeout","approx_end","end_band","margin","flat","tilt_limit"}),
                ("Levelling",{"discovery_slew","low","probe","trim_limit","correction","preferred_time","relaxed_time",
                               "plate","seated_contact","target_roll","target_pitch","level_spread_tol","level_approach_tol"}),
                ("Sweeps",{"cycles","distance_start","distance_end","distance_low_step","distance_mid_step","distance_high_step",
                           "distance_height_tol","distance_level_tol","distance_adjustments"}))
        grids={}
        for name,keys in groups:
            page=Q.QWidget()
            form=Q.QGridLayout(page)
            form.setColumnStretch(1,1);form.setColumnStretch(3,1)
            self.config_tabs.addTab(page,name)
            for key in keys:grids[key]=form
        self.config_dialog.resize(730,335)
        self.inputs={}
        options=[
            ("ceiling","Ceiling (mbar)",100,6000,6000,0),("step","Step (mbar)",10,1000,100,0),
            ("cycles","Sweep cycles",1,50,5,0),("slew","Fine slew (mbar/s)",50,6000,300,0),
            ("travel_slew","Travel slew (mbar/s)",50,6000,900,0),
            ("discovery_slew","Discovery near end (mbar/s)",20,6000,100,0),
            ("dwell","Min dwell (s)",1,60,5,1),("timeout","Settle timeout (s)",5,180,45,1),
            ("low","Low height (mm)",5,150,20,1),("approx_end","Expected end (mm)",30,350,205,1),
            ("end_band","Endpoint band (mm)",2,50,10,1),("margin","Contact margin (mm)",.5,30,5,1),
            ("flat","Plateau Δ (mm)",.05,.5,.2,2),("tilt_limit","Tilt bound (°)",.3,10,5,1),
            ("probe","Probe (mbar)",10,200,50,0),("trim_limit","Max trim (mbar)",50,1500,500,0),
            ("correction","Max trim step (mbar)",10,500,100,0),("preferred_time","±0.1° time (s)",10,300,90,0),
            ("relaxed_time","±0.2° extra (s)",10,300,60,0),
            ("level_spread_tol","Preferred level spread (mm)",.5,3,1,1),
            ("level_approach_tol","Anchor approach ±mm",1,5,3,1),("plate","Plate offset (mm)",0,30,6,1),
            ("seated_contact","Parked contact gap (mm)",0,100,0,1),("target_roll","Level roll ref. (°)",-15,15,0,2),
            ("target_pitch","Level pitch ref. (°)",-15,15,0,2),
            ("distance_start","Start height (mm)",10,350,10,1),
            ("distance_end","End height (mm)",0,350,0,1),
            ("distance_low_step","Distance step 10–30 mm",1,50,5,1),
            ("distance_mid_step","Distance step 30–100 mm",1,50,10,1),
            ("distance_high_step","Distance step above 100 mm",1,50,10,1),
            ("distance_height_tol","Distance height target (mm)",.2,2,1,1),
            ("distance_level_tol","Distance level spread (mm)",.5,3,2,1),
            ("distance_adjustments","Max distance adjustments",2,30,12,0),
        ]
        counts={}
        for key,label,lo,hi,default,dec in options:
            grid=grids[key]
            index=counts.get(grid,0);counts[grid]=index+1
            row,col=divmod(index,2);col*=2
            w=self._spin(lo,hi,default,dec);self.inputs[key]=w
            grid.addWidget(Q.QLabel(label),row,col);grid.addWidget(w,row,col+1)
        self.inputs["distance_end"].setSpecialValueText("Auto")
        self.inputs["level_spread_tol"].setToolTip("Preferred estimated maximum difference among FL, FR and rear-centre lift. Stop on a settled result within this spread; the existing angular acceptance remains an acceptable fallback.")
        self.inputs["level_approach_tol"].setToolTip("Four-point calibration only: stop refining the nominal height within this band. Actual measured height is used for the anchor. Highest-point contact recovery is unchanged.")
        for grid,count in counts.items():grid.setRowStretch((count+1)//2,1)

        # Shared live monitoring remains visible whichever test is selected.
        monitor=Q.QGroupBox("Live measurements")
        layout.addWidget(monitor)
        readings=Q.QGridLayout(monitor)
        readings.setContentsMargins(6,3,6,3);readings.setVerticalSpacing(1)
        self.height_label=self.owner._readout(10,True)
        self.roll_label=self.owner._readout(9)
        self.pitch_label=self.owner._readout(9)
        self.spread_label=self.owner._readout(9)
        for col,(desc,w) in enumerate((("FL lift (mm)",self.height_label),("Roll Δ (°)",self.roll_label),
                                       ("Pitch Δ (°)",self.pitch_label),("Level spread est. (mm)",self.spread_label))):
            readings.addWidget(Q.QLabel(desc),0,col,QtCore.Qt.AlignHCenter)
            w.setAlignment(QtCore.Qt.AlignCenter)
            readings.addWidget(w,1,col,QtCore.Qt.AlignHCenter)
            readings.setColumnStretch(col,1)
        self.level_progress=self.owner._fixed_status("No test started")
        layout.addWidget(self.level_progress)

        pg=Q.QGroupBox("Live pressures (mbar)")
        layout.addWidget(pg)
        p=Q.QGridLayout(pg)
        p.setContentsMargins(6,3,6,3);p.setVerticalSpacing(1)
        self.sent_labels=[];self.actual_labels=[]
        p.addWidget(Q.QLabel("Last sent"),1,0)
        p.addWidget(Q.QLabel("Readback"),2,0)
        for i in range(6):
            channel=f"{i}"+(" · FL" if i==FL else " · FR" if i==0 else "")
            p.addWidget(Q.QLabel(channel),0,i+1,QtCore.Qt.AlignHCenter)
            for row,arr in ((1,self.sent_labels),(2,self.actual_labels)):
                w=self.owner._readout(7);w.setAlignment(QtCore.Qt.AlignCenter)
                arr.append(w);p.addWidget(w,row,i+1,QtCore.Qt.AlignHCenter)
            p.setColumnStretch(i+1,1)
        self.feedback=self.owner._fixed_status("No Festo pressure response required")
        p.addWidget(self.feedback,3,0,1,7)

        # Test-specific widgets retain their original handlers and attributes.
        self.control_tabs=BoldTabWidget()
        layout.addWidget(self.control_tabs,1)
        self.pressure_page=Q.QWidget();self.level_page=Q.QWidget();self.distance_page=Q.QWidget()
        for page,name in ((self.pressure_page,"Pressure"),(self.level_page,"4-point calibration"),
                          (self.distance_page,"Distance sweep")):
            self.control_tabs.addTab(page,name)
        pressure_layout=Q.QVBoxLayout(self.pressure_page)
        pressure_layout.setContentsMargins(6,5,6,5);pressure_layout.setSpacing(4)
        manual_box=Q.QGroupBox("Manual pressures and pressure sweep ratios")
        pressure_layout.addWidget(manual_box)
        p=Q.QGridLayout(manual_box)
        p.setContentsMargins(6,4,6,4)
        p.addWidget(Q.QLabel("Manual target (mbar)"),1,0)
        p.addWidget(Q.QLabel("Sweep ratio"),2,0)
        self.manual=[];self.ratios=[]
        for i in range(6):
            label=f"{i}"+(" · FL" if i==FL else " · FR" if i==0 else "")
            p.addWidget(Q.QLabel(label),0,i+1,QtCore.Qt.AlignHCenter)
            m=self._spin(0,6000,0);r=self._spin(.1,3,1,3)
            if i==FL:r.setEnabled(False)
            self.manual.append(m);self.ratios.append(r)
            p.addWidget(m,1,i+1);p.addWidget(r,2,i+1)
            p.setColumnStretch(i+1,1)
        ctl=Q.QHBoxLayout();pressure_layout.addLayout(ctl)
        self.manual_btn=Q.QPushButton("Apply manual");self.manual_btn.clicked.connect(self._manual)
        self.sweep_btn=Q.QPushButton("Start pressure sweep");self.sweep_btn.clicked.connect(lambda:self._start("sweep"))
        ctl.addWidget(self.manual_btn);ctl.addWidget(self.sweep_btn)
        range_box=Q.QGroupBox("Encoder range check")
        pressure_layout.addWidget(range_box)
        range_layout=Q.QVBoxLayout(range_box)
        range_layout.setContentsMargins(6,4,6,4);range_layout.setSpacing(4)
        self.range_btn=Q.QPushButton("Range check")
        self.range_btn.setToolTip("Ramp equal pressures from parked, check the encoder endpoint and return to parked. Uses existing discovery and travel settings.")
        self.range_btn.clicked.connect(lambda:self._start("range"))
        range_layout.addWidget(self.range_btn)
        self.range_result_label=Q.QLabel("Run from parked to check the encoder plateau. Equal pressures; no levelling.")
        self.range_result_label.setWordWrap(True)
        range_layout.addWidget(self.range_result_label)
        pressure_layout.addStretch()

        level_layout=Q.QVBoxLayout(self.level_page)
        level_layout.setContentsMargins(6,5,6,5);level_layout.setSpacing(4)
        controls=Q.QHBoxLayout();level_layout.addLayout(controls)
        self.level_btn=Q.QPushButton("Start 4-point levelling")
        self.level_btn.clicked.connect(lambda:self._start("level"))
        controls.addWidget(self.level_btn)
        self.confirm_btn=Q.QPushButton("Continue to next height")
        self.confirm_btn.clicked.connect(self._continue);controls.addWidget(self.confirm_btn)
        level_body=Q.QHBoxLayout();level_layout.addLayout(level_body)
        results=Q.QGroupBox("Most recent four-point test")
        level_body.addWidget(results,1)
        table=Q.QGridLayout(results)
        table.setContentsMargins(6,4,6,4);table.setVerticalSpacing(2);table.setHorizontalSpacing(8)
        for col,header in enumerate(("Point","Target mm","Lift mm","Result")):
            label=Q.QLabel(header);label.setStyleSheet("font-weight:bold;");table.addWidget(label,0,col)
        self.level_cells=[]
        for i in range(4):
            table.addWidget(Q.QLabel(str(i+1)),i+1,0)
            cells=[]
            for j,value in enumerate(("—","—","Pending"),1):
                label=self.owner._fixed_status(value)
                if j==3:label.setMinimumWidth(label.fontMetrics().horizontalAdvance("Unsuccessful · awaiting record")+8)
                table.addWidget(label,i+1,j);cells.append(label)
            self.level_cells.append(cells)
        for j in (1,2,3):table.setColumnStretch(j,1)
        lg=Q.QGroupBox("Manual top-of-checker-plate heights")
        level_body.addWidget(lg,1)
        g=Q.QGridLayout(lg)
        g.setContentsMargins(6,4,6,4);g.setVerticalSpacing(3)
        self.manual_top={};self.corrected_labels={}
        for j,pt in enumerate(("FL","FR","RC")):
            w=Q.QLineEdit();w.setPlaceholderText("floor to top (mm)");self.manual_top[pt]=w
            w.textChanged.connect(self._manual_preview)
            g.addWidget(Q.QLabel(("Rear centre" if pt=="RC" else pt)+(" (optional)" if pt=="FL" else "")),j*2,0)
            g.addWidget(w,j*2,1)
            label=self.owner._fixed_status("Contact: —")
            self.corrected_labels[pt]=label;g.addWidget(label,j*2+1,0,1,2)
        g.setColumnStretch(1,1)
        g.setRowStretch(6,1)
        self.record_btn=Q.QPushButton("Record manual measurements")
        self.record_btn.clicked.connect(lambda:self._record(False))
        self.skip_btn=Q.QPushButton("Skip manual measurements")
        self.skip_btn.clicked.connect(lambda:self._record(True))
        lr=Q.QHBoxLayout();level_layout.addLayout(lr)
        lr.addWidget(self.record_btn);lr.addWidget(self.skip_btn)
        if self.twin:
            self.fill_sim_btn=Q.QPushButton("Fill simulated manual heights")
            self.fill_sim_btn.clicked.connect(self._fill_simulated)
            lr.addWidget(self.fill_sim_btn)
        level_layout.addStretch()

        distance_layout=Q.QVBoxLayout(self.distance_page)
        distance_layout.setContentsMargins(6,5,6,5);distance_layout.setSpacing(4)
        source_box=Q.QGroupBox("Calibration")
        distance_layout.addWidget(source_box)
        source=Q.QVBoxLayout(source_box)
        source.setContentsMargins(6,4,6,4);source.setSpacing(3)
        self.load_calibration_btn=Q.QPushButton("Open calibration CSV…")
        self.load_calibration_btn.clicked.connect(self._load_calibration)
        chooser=Q.QHBoxLayout()
        chooser.addWidget(self.load_calibration_btn)
        self.browse_calibration_btn=Q.QPushButton("Open saved runs…")
        self.browse_calibration_btn.clicked.connect(self._browse_saved_runs)
        chooser.addWidget(self.browse_calibration_btn)
        source.addLayout(chooser)
        self.calibration_label=Q.QLabel("Load a saved CSV or record levelling points")
        self.calibration_label.setWordWrap(True)
        source.addWidget(self.calibration_label)
        self.calibration_filename=Q.QLabel("")
        self.calibration_filename.setSizePolicy(Q.QSizePolicy.Ignored,Q.QSizePolicy.Fixed)
        self.calibration_filename.setMinimumHeight(self.calibration_filename.fontMetrics().height()+5)
        source.addWidget(self.calibration_filename)
        sweep_box=Q.QGroupBox("Sweep settings")
        distance_layout.addWidget(sweep_box)
        sweeps=Q.QVBoxLayout(sweep_box)
        sweeps.setContentsMargins(6,4,6,4);sweeps.setSpacing(3)
        self.distance_settings_label=Q.QLabel("")
        self.distance_settings_label.setWordWrap(True)
        sweeps.addWidget(self.distance_settings_label)
        self.distance_details=Q.QLabel("No distance sweep started")
        self.distance_details.setWordWrap(True)
        distance_layout.addWidget(self.distance_details)
        self.distance_btn=Q.QPushButton("Start levelled distance sweep")
        self.distance_btn.clicked.connect(lambda:self._start("distance"))
        distance_layout.addWidget(self.distance_btn)
        distance_layout.addStretch()
        self.dtop_page=DtopPage(self)
        self.control_tabs.addTab(self.dtop_page,"D-to-P validation")

        # Global actions are never hidden by the selected pressure subtab.
        controls=Q.QHBoxLayout();layout.addLayout(controls)
        self.save_test_btn=Q.QPushButton("Save test CSVs…")
        self.save_test_btn.clicked.connect(self._save_test)
        self.save_test_btn.setToolTip("Save the full and pressure-steps CSVs, including incomplete tests. Available when not moving.")
        controls.addWidget(self.save_test_btn)
        for attr,label,fn in (("hold_btn","Hold / abort test",self._hold),("floor_btn","Return to parked position",self._floor)):
            b=Q.QPushButton(label);b.clicked.connect(fn);setattr(self,attr,b);controls.addWidget(b)
        for w in self.inputs.values():w.valueChanged.connect(self._summary)
        self.payload.valueChanged.connect(lambda *_:self._refresh())
        for key in ("distance_start","distance_end","margin"):
            self.inputs[key].valueChanged.connect(lambda *_:self._refresh())
        self._summary()
        self._refresh()

    def _summary(self,*_):
        x={k:w.value() for k,w in self.inputs.items()}
        self.config_summary.setText(f"Ceiling {x['ceiling']} mbar | Step {x['step']} mbar | "
                                    f"Travel/Fine {max(x['travel_slew'],x['slew'])}/{x['slew']} mbar/s | Expected end {x['approx_end']:g} mm | Plate {x['plate']:g} mm")
        self.distance_settings_label.setText(
            f"Start: {x['distance_start']:g} mm · End: {self.inputs['distance_end'].text()} (limited by data and contact margin)\n"
            f"Steps: {x['distance_low_step']:g} mm (10–30), {x['distance_mid_step']:g} mm (30–100), "
            f"{x['distance_high_step']:g} mm (100+)\n"
            f"Height tolerance: ±{x['distance_height_tol']:g} mm · "
            f"Level spread: {x['distance_level_tol']:g} mm · "
            f"Max adjustments: {x['distance_adjustments']}")

    def _show_settings(self):
        if not self.armed:self.config_dialog.exec_()

    def settings(self):
        d={k:w.value() for k,w in self.inputs.items()}
        d.update(payload=self.payload.value(),ratios=tuple(r.value() for r in self.ratios))
        cfg=Settings(**d);cfg.validate()
        if cfg.dwell<self.owner.window.value():
            raise ValueError("Minimum dwell must be at least the averaging window")
        return cfg

    def get_config(self):
        return {"ip":self.ip.text(), "payload":self.payload.value(),
                "ratios":[r.value() for r in self.ratios],
                **{k:w.value() for k,w in self.inputs.items()}}

    def load_config(self,d):
        if not isinstance(d,dict): return
        if "ip" in d and not self.twin:self.ip.setText(str(d["ip"]))
        if "payload" in d:self.payload.setValue(float(d["payload"]))
        for k,w in self.inputs.items():
            if k in d:
                w.setValue(float(d[k]) if isinstance(w,Q.QDoubleSpinBox) else int(d[k]))
        for i,v in enumerate(d.get("ratios",[])[:6]):
            if i!=FL:self.ratios[i].setValue(float(v))

    def _samples(self):
        now=time.monotonic()
        return now,sample(self.owner._row(now)),sample(self.owner._row(now,True))

    def _read_calibration(self,path,cfg,run_id=None):
        return read_calibration(path,cfg,simulated=self.twin,points=self.owner.points,
                                axis_map=self.owner.map_text,channel=self.owner.ch.value(),
                                lookup=interpolate_pressure,run_id=run_id)

    def _browser(self):
        if self.run_browser is None:
            self.run_browser=SavedRunsDialog(self)
        return self.run_browser

    def _browse_saved_runs(self):
        if not self._can_export_copies():
            self.owner._notice("Wait for a paused test before browsing saved runs.")
            return
        dialog=self._browser()
        dialog.scan()
        dialog.show();dialog.raise_();dialog.activateWindow()

    def _load_calibration(self):
        """Inspect first; no change to active calibration, payload or output."""
        if not self._can_export_copies():
            self.owner._notice("Wait for a paused test before opening a CSV.")
            return
        self.owner._notice("Select the saved pressure_steps.csv in the file picker.")
        try:
            parent=self.run_browser if self.run_browser and self.run_browser.isVisible() else self.window()
            path,_=Q.QFileDialog.getOpenFileName(parent,"Inspect levelling pressure_steps.csv",
                str(self.calibration_directory),"CSV files (*.csv)",options=Q.QFileDialog.DontUseNativeDialog)
            if not path:
                self.owner._notice("Calibration review cancelled; current calibration unchanged.")
                return
            if not self._can_export_copies():
                raise ValueError("Test state changed; wait for a pause and open again.")
            dialog=self._browser()
            dialog.open_file(path)
            self.calibration_directory=Path(path).parent
            dialog.show();dialog.raise_();dialog.activateWindow()
            self.owner._notice("Review only — select the run and click Use for distance sweep to activate it.")
        except Exception as ex:
            message=f"{type(ex).__name__}: {ex}"
            self.owner._notice(f"Cannot open calibration: {message}")
            Q.QMessageBox.warning(self.window(),"Cannot open calibration",message)
        finally:
            self._refresh()

    def _activation_block(self,run):
        if run is None:return "Select a run."
        if run.blocked:return run.blocked[0]
        if self.armed and not (self.controller.state in ("idle","done") and self.sent==ZERO):
            return "Return to parked before applying a calibration."
        if self.armed and abs(self.controller.cfg.payload-run.payload)>.001:
            return f"Payload differs ({self.controller.cfg.payload:g} vs {run.payload:g} kg). Park and disarm to change it."
        if not self.armed and self.owner.recording:
            return "Stop the recording before applying a calibration."
        if not calibration_source_allowed(run.source, self.twin):
            return "Simulated calibration cannot drive the live platform. Review only."
        return ""

    def _activation_config(self,run):
        issue=self._activation_block(run)
        if issue:raise ValueError(issue)
        cfg=self.controller.cfg if self.armed else self.settings()
        if not self.armed:
            if not self.payload.minimum()<=run.payload<=self.payload.maximum() or abs(round(run.payload,self.payload.decimals())-run.payload)>.001:
                raise ValueError("Recorded payload cannot be represented in the Payload field.")
            cfg=replace(cfg,payload=run.payload)
        return cfg

    def _activate_review(self,run):
        """Apply only an explicitly reviewed, revalidated run; no movement."""
        parent=self.run_browser or self.window()
        try:
            cfg=self._activation_config(run)
            # The same run and data must still be present after review.
            def current_run():
                return next((r for r in inspect_csv(run.path) if r.run==run.run),None)
            if current_run()!=run:
                raise ValueError("Saved run changed; reopen the CSV and review it again.")
            data=self._read_calibration(run.path,cfg,run.run)
            if Q.QMessageBox.question(parent,"Use saved calibration",
                f"Use run {run.run} with {len(data['anchors'])} qualified anchors for {run.payload:g} kg? "
                + ("Physical calibration in the simulator; simulated response may differ from the captured platform. "
                   if self.twin and run.source=="physical" else
                   "Simulated calibration for workflow testing. " if self.twin else
                   "Confirm the actual payload and measuring arrangement match the capture. ")
                + ("The Payload field will be set to the recorded value. " if not self.armed else "")
                + "No movement will be requested.",
                Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)!=Q.QMessageBox.Yes:
                return False
            use_seeds=False
            if len(data["seeds"])>len(data["anchors"]):
                extra=", ".join(f"{h:.1f}" for h,w in data["seeds"] if (h,w) not in data["anchors"])
                use_seeds=Q.QMessageBox.question(parent,"Provisional pressure estimates",
                    f"Use the initial settled readings at {extra} mm for pressure estimates? "
                    "They were not confirmed at manual recording. This may extend the sweep range. "
                    "No uses only confirmed points.",Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)==Q.QMessageBox.Yes
            # Modal confirmations dispatch timers: recheck state, settings,
            # selected run, and all original import constraints before commit.
            actual_cfg=self._activation_config(run)
            if actual_cfg!=cfg or current_run()!=run or self._read_calibration(run.path,actual_cfg,run.run)!=data:
                raise ValueError("Configuration or saved calibration changed; review and apply again.")
            if use_seeds:data["selected_seeds"]=data["seeds"]
            if self.armed:self.controller.use_calibration(data)
            else:self.payload.setValue(run.payload)
            self.loaded_path=run.path
            self.loaded_calibration=data
            self.calibration_directory=run.path.parent
            self.owner._notice(f"Selected {len(data['anchors'])} qualified anchors for {run.payload:g} kg from {data['source']}.")
            self.owner.tabs.setCurrentWidget(self)
            self.control_tabs.setCurrentWidget(self.distance_page)
            return True
        except Exception as ex:
            self.owner._notice(f"Cannot use calibration: {ex}")
            Q.QMessageBox.warning(parent,"Cannot use calibration",str(ex))
            return False
        finally:
            self._refresh()

    def _arm(self):
        if not self.live or self.armed or self.latched:return
        try:
            cfg=self.settings()
            if self.owner.recording: raise ValueError("Stop the current recording before arming")
            if self.owner.ref.currentText()!="FL" or not self.owner.invert.isChecked():
                raise ValueError("Select FL and enable encoder inversion in Setup")
            now,s,avg=self._samples()
            if avg is None or not avg.stable or abs(avg.height)>1:
                raise ValueError("Both sensors must be fresh and stable; set the parked encoder zero and IMU datum")
            if max(abs(avg.roll-cfg.target_roll),abs(avg.pitch-cfg.target_pitch))>cfg.tilt_limit:
                raise ValueError("Parked inclination outside configured test bound")
            message=("Simulated encoder and IMU only. " +
                     ("Confirm the endpoint is an isolated EasyIP emulator, NOT a physical Festo: "+self.owner.twin_ip
                      if self.owner.twin_ip else "Offline test; no network output.") +
                     (" Encoder, IMU and pressure measurements are synthetic; USB scale readings may be physical. "
                      "Arm starts recording." if self.owner.usb_scale else
                      " All measurements are synthetic. Arm starts recording.") if self.twin else
                     "Confirm at the parked position, FL encoder zero/inversion and verified IMU level reference; "
                     "ground-loading valve 5 = FL, valve 0 = FR; target IP and pressure/travel/tilt limits approved; "
                     "secured ballast, nobody on or near platform, physical E-stop ready, all other senders stopped. "
                     "Readback is optional. Arm starts recording, not motion.")
            answer=Q.QMessageBox.question(self,"Arm TWIN (simulated)" if self.twin else "Arm direct pressure output",message,
                Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)
            if answer!=Q.QMessageBox.Yes:return
            # Recheck freshness after the modal dialogue before opening output.
            now,s,avg=self._samples()
            if avg is None or not avg.stable or abs(avg.height)>1:
                raise ValueError("Parked reading changed while confirming; check again")
            endpoint=(self.owner.twin_ip or "offline") if self.twin else self.ip.text().strip()
            link=self.link_factory(endpoint,Path(__file__).resolve().parents[2])
            try:
                self.owner._log_toggle()
                if not self.owner.recording:raise ValueError("Cannot start recovery recording")
            except BaseException:
                link.close();raise
            self.link=link;self.controller=Controller(cfg,self.owner.points);self.sent=ZERO;self.last_tx=0
            self.last_actual=None
            if self.loaded_path is not None:
                try:
                    data=self._read_calibration(self.loaded_path,cfg,self.loaded_calibration["run"])
                    if any(data[k]!=self.loaded_calibration[k] for k in ("anchors","seeds","scout","end","reason","utc","payload","measurement_source")):
                        raise ValueError("Calibration or applicable bounds changed; review and apply the CSV again")
                    if self.loaded_calibration.get("selected_seeds"):
                        if self.loaded_calibration["selected_seeds"]!=data["seeds"]:
                            raise ValueError("Calibration changed; reload the CSV")
                        data["selected_seeds"]=data["seeds"]
                    self.controller.use_calibration(data)
                    self.loaded_calibration=data
                except (OSError,ValueError) as ex:
                    self.loaded_path=None;self.loaded_calibration=None
                    self.owner._notice(f"Armed without loaded calibration: {ex}")
            self.owner._enable_controls()
        except Exception as ex:self.owner._notice(f"Arm failed: {ex}");self.status.setText(str(ex))
        self._refresh()

    def _manual(self):
        if not self.armed:return
        try:
            now,s,avg=self._samples()
            if s is None:raise ValueError("Fresh sensors required")
            self.controller.manual(tuple(w.value() for w in self.manual),now)
        except ValueError as ex:self.owner._notice(str(ex))
        self._refresh()

    def _start(self,mode):
        if not self.armed:return
        try:
            now,s,avg=self._samples()
            if mode=="level":
                c=self.controller
                message=("Run range discovery, return to parked and automatically move to the first levelling point? "
                         f"Travel rate {max(c.cfg.travel_slew,c.cfg.slew):g} mbar/s; fine rate {c.cfg.slew:g} mbar/s. "
                         "Confirm the area is clear for the complete movement.")
                if Q.QMessageBox.question(self,"Start four-point calibration",message,
                    Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)!=Q.QMessageBox.Yes:return
                now,s,avg=self._samples()
            if mode=="distance":
                c=self.controller
                if self.owner.points is None:
                    raise ValueError("Apply verified measurement coordinates in Setup before arming")
                if not c.calibration:
                    raise ValueError("Load a saved calibration CSV or record qualified levelling points first")
                high=c.sweep_high()
                if high<c.cfg.distance_start:raise ValueError(f"Start exceeds usable end {high:.1f} mm; change Test parameters → Sweeps")
                message=(f"Run an automatic ascending and descending distance sweep from {c.cfg.distance_start:g} to {high:.1f} mm "
                         f"using {len(c.calibration)} qualified anchors for {c.cfg.payload:g} kg? "
                         + (f"Source: {c.calibration_source}. " if c.calibration_source else "") +
                         "No manual measurement pauses. Confirm parked position, same payload, "
                         "encoder contact/range, exclusion of people and equipment and independent E-stop readiness."
                         if not self.twin else
                         f"Run simulated automatic ascending and descending distance sweep from {c.cfg.distance_start:g} to {high:.1f} mm? Source: {c.calibration_source or 'current test'}")
                if Q.QMessageBox.question(self,"Start distance sweep",message,
                    Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)!=Q.QMessageBox.Yes:return
                now,s,avg=self._samples()
            self.controller.start(mode,now,avg)
            if mode=="level":
                self.loaded_path=None;self.loaded_calibration=None
                self.level_rows.clear();self.level_targets=[]
            for w in self.manual_top.values():w.clear()
        except ValueError as ex:self.owner._notice(str(ex))
        self._refresh()

    def _test_recording(self):
        return self.owner.recording or self.owner.current or self.owner._selected_session()

    def _can_export_copies(self):
        # Shared by the bundled and individual CSV export buttons.
        return not self.armed or self.controller.state in (
            "idle","held","fault","manual_measure","next_level","done")

    def _can_save_test(self):
        rec=self._test_recording()
        return bool(rec is not None and (rec.stream_path.is_file() or rec.steps_path.is_file()) and
                    self._can_export_copies())

    def _update_save_button(self):
        self.save_test_btn.setEnabled(self._can_save_test())

    def _save_test(self):
        if not self._can_save_test():
            return
        rec=self._test_recording()
        destination=Q.QFileDialog.getExistingDirectory(self,"Save test CSVs — select destination folder",str(default_capture_dir()),options=Q.QFileDialog.ShowDirsOnly|Q.QFileDialog.DontUseNativeDialog)
        if not destination:
            return
        # Modal file dialog runs timers. Recheck state and recording identity.
        if not self._can_save_test() or self._test_recording() is not rec:
            self.owner._notice("Test state changed; hold the test before saving.")
            return
        try:
            folder=rec.export_test_copy(destination)
            self.calibration_directory=folder
            self.owner._notice(f"Test CSVs saved to {folder}")
            Q.QMessageBox.information(self,"Test CSVs saved",f"CSV copies saved in:\n{folder}\n\nRecovery originals retained. Recording is unchanged.")
        except (OSError,ValueError) as ex:
            Q.QMessageBox.warning(self,"Save test CSVs",str(ex))

    def _hold(self):
        if self.armed:
            self.controller.hold("Held — test aborted; last sent pressures retained")
            now=time.monotonic();row=self.owner._row(now);avg=self.owner._row(now,True)
            self.controller._event("hold",sample(row),"operator hold",now)
            try:self._write_events(now,row,avg)
            except (OSError,ValueError) as ex:self.storage_fault(ex)
            self._refresh()

    def _floor(self):
        if self.armed:
            # Permit a deliberate zero-pressure return even if sensors failed.
            if self.controller.state=="fault":
                answer=Q.QMessageBox.question(self,"Return to parked position",
                    "Confirm simulated return to zero?" if self.twin else
                    "Sensor or test fault. Confirm a controlled zero-pressure return is appropriate. "
                    "Use the independent hardware procedure if not.",
                    Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)
                if answer!=Q.QMessageBox.Yes:return
            self.controller.return_floor(time.monotonic())
            self._refresh()

    def _continue(self):
        if not self.armed:return
        c=self.controller
        destination="the next height"
        message=(f"Continue to {destination} in the simulation?" if self.twin else
                 f"Confirm the manual measurement is complete, all people and equipment are clear, and movement to {destination} is intended.")
        if Q.QMessageBox.question(self,"Confirm next height",message,
            Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)!=Q.QMessageBox.Yes:return
        try:
            now,s,avg=self._samples();self.controller.continue_levels(now,avg)
        except ValueError as ex:self.owner._notice(str(ex))
        self._refresh()

    def _fill_simulated(self):
        if not self.twin or not self.armed or self.controller.state!="manual_measure":
            return
        row=self.owner._row(time.monotonic(),True)
        if not row["stable"]:return
        cfg=self.controller.cfg
        plant=getattr(self.owner,"realistic_plant",None)
        if plant is not None:
            readings=plant.manual_top_heights(self.controller.points,cfg.plate,cfg.seated_contact)
            for pt,w in self.manual_top.items():w.setText(f"{readings[pt]:.1f}")
            return
        for pt,w in self.manual_top.items():
            h=row["height_"+pt+"_mm"]
            if h=="":h=row["encoder_height_mm"]
            w.setText(f"{float(h)+cfg.plate+cfg.seated_contact:.2f}")

    def _manual_preview(self,*_):
        cfg=self.controller.cfg if self.armed else None
        for pt,w in self.manual_top.items():
            try:
                top=float(w.text());contact,lift=corrected_manual(top,cfg.plate if cfg else self.inputs["plate"].value(),
                                                                 cfg.seated_contact if cfg else self.inputs["seated_contact"].value())
                self.corrected_labels[pt].setText(f"Contact {contact:.1f} mm; lift {lift:.1f} mm")
            except (ValueError,TypeError):
                self.corrected_labels[pt].setText("Contact: —")

    def _record(self,skip):
        if not self.armed:return
        try:
            now,s,avg=self._samples()
            values={pt:(None if skip or not w.text().strip() else float(w.text())) for pt,w in self.manual_top.items()}
            c=self.controller
            result=c.pending_level["result"] if c.pending_level is not None else None
            c.record_manual(now,s,avg,values,skip)
            result=self.controller.events[-1]["status"].split(" (")[0] if self.controller.events else result
            self.recorded_level=(c,c.run_id,c.level_index,result)
            self._write_events(now,self.owner._row(now),self.owner._row(now,True))
            for w in self.manual_top.values():w.clear()
        except (OSError,ValueError) as ex:
            self.owner._notice(f"Manual record: {ex}")
            if isinstance(ex,OSError):self.storage_fault(ex)
            elif self.controller.events:
                try:self._write_events(now,self.owner._row(now),self.owner._row(now,True))
                except (OSError,ValueError) as write_error:self.storage_fault(write_error)
        self._refresh()

    def _disarm(self,closing=False):
        if not self.armed:
            if closing and self.latched and not self.safety_ack:
                answer=Q.QMessageBox.warning(self,"Physical safety check",
                    "Twin output stopped after a fault. Close the simulator?" if self.twin else
                    "Output stopped after a fault. Confirm independent physical procedure has made the platform safe before closing.",
                    Q.QMessageBox.Yes|Q.QMessageBox.Cancel,Q.QMessageBox.Cancel)
                if answer!=Q.QMessageBox.Yes:return False
                self.safety_ack=True
            return True
        safe=self.sent==ZERO and self.controller.state in ("idle","done")
        if not safe:
            # Modal Qt dialogs still dispatch timers. Stop advancing the
            # sequence before requesting physical confirmation.
            self.controller.hold("Stop TX requested — holding last sent pressures",fault=self.controller.state=="fault")
            self._refresh()
            answer=Q.QMessageBox.warning(self,"Stop transmission — not E-stop",
                "Stop twin transmission with nonzero simulated pressures? Restart required before rearming." if self.twin else
                "Existing valve pressure may remain. Confirm physical E-stop/independent procedure has made the platform safe. "
                "Nonzero stop requires restart before rearming.",
                Q.QMessageBox.Yes|Q.QMessageBox.Cancel,Q.QMessageBox.Cancel)
            if answer!=Q.QMessageBox.Yes:return False
            self.latched=True;self.safety_ack=True
        self.link.close();self.link=None
        if self.owner.recording:self.owner._stop_log()
        self.owner._enable_controls();self._refresh()
        if not closing:
            self.owner.tabs.setCurrentIndex(3)
        return True

    def storage_fault(self,ex):
        if self.armed:
            self.controller.hold(f"Capture write failed: {ex}; pressure increases suspended",True)
            self._refresh()

    def output_fault(self,ex):
        if self.controller:self.controller.hold(f"Output fault: {ex}; physical state unknown",True)
        if self.link:
            try:self.link.close()
            finally:self.link=None
        self.latched=True;self.safety_ack=False
        if self.owner.recording:self.owner._stop_log()
        self.owner._notice("Twin output fault — check emulator and restart" if self.twin else "Output fault — use independent hardware procedure before restart")
        self.owner._enable_controls();self._refresh()

    def meta(self,now):
        extra=self.owner.weight.meta(now) if hasattr(self.owner,"weight") else {}
        if not self.armed:return dict(extra,payload_kg=self.payload.value())
        c=self.controller
        d=dict(payload_kg=c.cfg.payload,pressure_mode=c.mode,pressure_state=c.state,
               pressure_action=c.action,pressure_direction=c.direction,pressure_cycle=c.cycle or "",
               pressure_test_run=c.run_id or "",calibration_run=c.calibration_run if c.mode=="distance" else "",
               calibration_source=c.calibration_source if c.mode=="distance" else "",
               pressure_nominal_mbar=c.nominal,pressure_level=c.level_index+1 if c.level_index>=0 else "",
               pressure_target_height_mm=0 if c.action in ("return","distance_return","range_return","scout_return","dtop_return") else
               c.targets[c.level_index] if 0<=c.level_index<len(c.targets) else "",
               pressure_status=c.status,contact_endpoint_mm=c.end_height if c.end_height is not None else "",
               contact_endpoint_reason=c.end_reason,contact_range_ceiling_mm=c.contact_ceiling,
               plate_thickness_mm=c.cfg.plate,seated_contact_mm=c.cfg.seated_contact,
               parked_contact_mm=c.cfg.seated_contact,
               distance_height_tol_mm=c.cfg.distance_height_tol,distance_level_tol_mm=c.cfg.distance_level_tol,
               level_target_roll_deg=c.cfg.target_roll,level_target_pitch_deg=c.cfg.target_pitch,
               level_spread_tol_mm=c.cfg.level_spread_tol,level_approach_tol_mm=c.cfg.level_approach_tol)
        if c.mode=="distance":
            d.update(distance_seed_source=c.distance_seed_source,distance_adjustment_count=c.distance_count)
            d.update({f"distance_seed_mbar_{i}":v for i,v in enumerate(c.distance_seed)})
            if c.last_sample is not None and 0<=c.level_index<len(c.targets):
                target=0 if c.action in ("return","distance_return","scout_return") else c.targets[c.level_index]
                d["distance_height_error_mm"]=c.last_sample.height-target
        if c.mode=="dtop" and c.dtop_plan:
            plan=c.dtop_plan
            pt=plan.points[c.level_index] if 0<=c.level_index<len(plan.points) and c.action=="dtop_point" else None
            d.update(event_fields(dict(dtop_file=plan.table.name,dtop_sha256=plan.table.sha256,
                       dtop_geometry=plan.geometry,dtop_tare_kg=40.,dtop_equivalent_load_kg=plan.equivalent_load,
                       dtop_stop_height_mm=plan.stop_height,dtop_branch=pt.direction if pt else "",
                       dtop_compressions=pt.compressions if pt else ())))
        if c.last_sample is not None:
            d["estimated_level_span_mm"]=c.predicted_level_span(c.last_sample)
            d["encoder_contact_status"]="near limit / unverified" if c.last_sample.height>=c.contact_ceiling else "within configured range"
        if c.transmit:d.update({f"command_mbar_{i}":v for i,v in enumerate(self.sent)})
        d.update({f"goal_mbar_{i}":v for i,v in enumerate(c.goal)})
        actual=self.link.actual(now)
        if actual is not None:d.update({f"read_mbar_{i}":v for i,v in enumerate(actual)})
        d.update(extra)
        return d

    def _write_events(self,now,row,avg):
        if not self.controller:return
        for e in self.controller.take_events():
            if not self.owner.recording:raise OSError("No active recovery recording")
            s=e["sample"]
            data=dict(avg if s is not None and s.stable else row)
            data.update(self.meta(now))
            data.update(kind=e["kind"],pressure_mode=e["mode"],pressure_action=e["action"],
                        pressure_test_run=e.get("test_run",""),calibration_run=e.get("calibration_run",""),
                        calibration_source=e.get("calibration_source",""),
                        pressure_state=e["event_state"],pressure_cycle=e["cycle"],pressure_direction=e["direction"],
                        pressure_nominal_mbar=e["nominal"],pressure_level=e["level"],
                        pressure_target_height_mm=e["target_mm"],pressure_status=e["status"],
                        contact_endpoint_mm=e["end_height"] if e["end_height"] is not None else "",
                        contact_endpoint_reason=e["end_reason"],settle_s=e.get("settle_s",""),
                        level_s=e.get("level_s",""),highest_test_mm=e.get("highest_test_mm",""),
                        pressure_result_reason=e.get("reason",""),
                        distance_seed_source=e.get("distance_seed_source",""),
                        distance_height_error_mm=e.get("height_error_mm",""),
                        distance_adjustment_count=e.get("distance_adjustments",""))
            if e["mode"]=="dtop":
                data.update(event_fields(e))
            if s is not None:
                data.update(encoder_height_mm=s.height,roll_delta_deg=s.roll,pitch_delta_deg=s.pitch,stable=s.stable,
                            estimated_level_span_mm=self.controller.predicted_level_span(s),
                            encoder_contact_status="near limit / unverified" if s.height>=self.controller.contact_ceiling or (e["kind"] in ("scout","scout_end") and "plateau" in e["status"]) else "within configured range")
            data.update({f"command_mbar_{i}":v for i,v in enumerate(e["sent"])})
            data.update({f"goal_mbar_{i}":v for i,v in enumerate(e["goal"])})
            if "distance_seed" in e:
                data.update({f"distance_seed_mbar_{i}":v for i,v in enumerate(e["distance_seed"])})
            if "initial_words" in e:data.update({f"initial_mbar_{i}":v for i,v in enumerate(e["initial_words"])})
            if e.get("initial") is not None:
                x=e["initial"];data.update(initial_height_mm=x.height,initial_roll_deg=x.roll,initial_pitch_deg=x.pitch)
            for pt,(top,contact,lift) in e.get("manual",{}).items():
                val=data.get("encoder_height_mm","") if pt=="FL" else data.get("height_"+pt+"_mm","")
                data.update({f"manual_{pt}_top_mm":top,f"manual_{pt}_contact_mm":contact,f"manual_{pt}_lift_mm":lift,
                             f"manual_{pt}_minus_encoder_or_estimate_mm":lift-float(val) if lift is not None and val!="" else ""})
            manual=e.get("manual",{})
            if manual:
                fl=manual["FL"][2]
                source="manual FL"
                if fl is None and s is not None:
                    fl=s.height;source="encoder FL"
                if fl is not None:
                    data["manual_FL_reference_source"]=source
                    for pt in ("FR","RC"):
                        x=manual[pt][2]
                        if x is not None:data[f"manual_{pt}_minus_FL_mm"]=x-fl
                    if all(manual[pt][2] is not None for pt in ("FR","RC")):
                        hs=[fl,manual["FR"][2],manual["RC"][2]]
                        data["manual_or_encoder_span_mm"]=max(hs)-min(hs)
            self.owner.recording.step(data)
            if e["mode"]=="dtop" and e["kind"]=="return":
                self.dtop_page.status.setText(self.controller.status)
            if e["kind"]=="dtop_step":
                self.dtop_page.rows.append(dict(target=e["target_mm"],direction=e["direction"],
                    fl=e["dtop_fl_mm"],fr=e["dtop_fr_mm"],rc=e["dtop_rc_mm"],
                    mean=e["dtop_mean_height_mm"],error=e["dtop_mean_error_mm"],spread=e["dtop_spread_mm"],
                    status=e["status"]))
            # UI-only view of successfully logged results. In particular,
            # distinguish a settled result from a recorded calibration point.
            if e["mode"]=="level" and e["level"] in (1,2,3,4):
                i=e["level"]-1
                if e["kind"] in ("level_result","level"):
                    self.level_rows[i]=(s.height if s else None,e["status"].split(":")[0].split(" (manual skipped)")[0],
                                        e["kind"]=="level")
                elif e["kind"]=="fault" and not self.level_rows.get(i,(None,"",False))[2]:
                    if i in self.level_rows:
                        self.level_rows[i]=(self.level_rows[i][0],"Fault · initial only",False)
                    else:self.level_rows[i]=(s.height if s else None,"Fault — not recorded",False)

    def _refresh_level_table(self):
        c=self.controller
        if c and c.mode=="level" and c.targets:
            self.level_targets=list(c.targets)
        for i,(target,actual,result) in enumerate(self.level_cells):
            target.setText(f"{self.level_targets[i]:.1f}" if i<len(self.level_targets) else "—")
            h,status,recorded=self.level_rows.get(i,(None,"Pending",False))
            if (c and c.mode=="level" and c.state=="manual_measure" and
                    c.level_index==i and c.pending_level is not None):
                # record_manual can recheck a drifting pose before saving it.
                h=c.pending_level["sample"].height;status=c.pending_level["result"];recorded=False
            actual.setText(f"{h:.1f}" if h is not None else "—")
            if status in ("Preferred","Acceptable"):status=status.lower()
            if status.startswith(("preferred","acceptable","unsuccessful")):
                message=status.capitalize()+(" · recorded" if recorded else " · awaiting record")
                color="#16803c" if not status.startswith("unsuccessful") else "#b91c1c"
            else:
                message=status;color="#b91c1c" if status.startswith("Fault") else ""
            result.setText(message)
            style=f"color:{color};font-weight:bold;" if color else ""
            if result.styleSheet()!=style:result.setStyleSheet(style)
            result.setToolTip(message)

    def tick(self,now,row,avg):
        s=sample(row)
        for label,val in zip((self.height_label,self.roll_label,self.pitch_label),
                             (s.height,s.roll,s.pitch) if s else (None,None,None)):
            label.setText("—" if val is None else f"{val:+.3f}")
        if s is not None and self.owner.points is not None:
            r=self.controller.cfg.target_roll if self.armed else self.inputs["target_roll"].value()
            p=self.controller.cfg.target_pitch if self.armed else self.inputs["target_pitch"].value()
            self.spread_label.setText(f"{level_span(s.roll,s.pitch,self.owner.points,r,p):.2f}")
        else:self.spread_label.setText("—")
        if not self.armed:return
        c=self.controller
        self.link.poll(now)
        try:
            c.tick(now,s,sample(avg),self.sent)
        except Exception as ex:
            c._fail(f"Test calculation fault: {ex}",s,now)
        try:
            self._write_events(now,row,avg)
        except (OSError,ValueError) as ex:
            self.storage_fault(ex)
        if c.transmit and now-self.last_tx>=.05:
            try:
                # Fixed increment per transmitted 50ms frame; no catch-up jump.
                words=slew(self.sent,c.goal,c.command_slew*.05)
                self.link.send(words)
                self.sent=words;c.sent=words;self.last_tx=now
            except Exception as ex:
                self.output_fault(ex);return
        self.last_actual=self.link.actual(now)
        self._refresh()

    def _refresh(self):
        armed=self.armed;c=self.controller
        state=c.state if c else ""
        self.config_box.setEnabled(not armed);self.config_btn.setEnabled(not armed)
        self.ip.setEnabled(not armed and not self.twin)
        self.payload.setEnabled(not armed)
        for i,r in enumerate(self.ratios):r.setEnabled(not armed and i!=FL)
        self.arm_btn.setEnabled(self.live and not armed and not self.latched)
        self.disarm_btn.setEnabled(armed)
        self.manual_btn.setEnabled(armed and state in ("idle","held","done"))
        self.sweep_btn.setEnabled(armed and state in ("idle","done") and self.sent==ZERO)
        self.level_btn.setEnabled(self.sweep_btn.isEnabled())
        self.range_btn.setEnabled(self.sweep_btn.isEnabled())
        paused=self._can_export_copies()
        self.load_calibration_btn.setEnabled(paused)
        self.browse_calibration_btn.setEnabled(paused)
        self.load_calibration_btn.setToolTip("Inspect a CSV without changing the active calibration" if paused
                                            else "Wait for a paused test before opening a CSV")
        if hasattr(self.owner,"saved_runs_btn"):
            self.owner.saved_runs_btn.setEnabled(paused)
        if self.run_browser and self.run_browser.isVisible():
            self.run_browser.update_controls()
        if armed and c.mode=="distance" and state=="fault" and not c.calibration:
            self.loaded_path=None;self.loaded_calibration=None
        data=self.loaded_calibration if not armed else None
        qualified=len(c.calibration) if c and armed else len(data["anchors"]) if data else 0
        self.distance_btn.setEnabled(self.sweep_btn.isEnabled() and qualified>=2 and self.owner.points is not None)
        if qualified>=2:
            high=c.sweep_high() if armed else min(data.get("selected_seeds",data["anchors"])[-1][0],
                data["ceiling"]-max(1.,self.inputs["margin"].value()),self.inputs["distance_end"].value() or float("inf"))
            start=self.inputs["distance_start"].value()
            provisional=bool(c.seed_points if armed else data.get("selected_seeds"))
            source=c.calibration_source if armed else data["source"]
            payload=c.cfg.payload if armed else data["payload"]
            note=f"{payload:g} kg · {qualified}/4 confirmed; {start:g}–{high:.1f} mm" + (" · Loaded CSV" if source else " · Current test")
            if self.twin and source and self.loaded_calibration and self.loaded_calibration.get("measurement_source")=="physical":
                note+=" · Physical capture in simulation"
            if provisional:note+=" · provisional seeds enabled"
            if start>high:note+=f" · start exceeds usable end; edit Sweeps"
            mismatch=not armed and abs(payload-self.payload.value())>.001
            if mismatch:note+=" · Payload differs — review and apply again"
            elif not armed:note+=" · Arm to use"
            self.calibration_label.setText(note)
            self.calibration_label.setStyleSheet("color:#a14a00;font-weight:bold;" if provisional or start>high or mismatch else "color:#16803c;font-weight:bold;" if source else "")
            self.calibration_label.setToolTip(source or "Current four-point test")
            active=self.loaded_calibration if source and self.loaded_calibration else None
            date=(active.get("utc","").replace("T"," ")[:19]+" UTC · ") if active and active.get("utc") else ""
            self.calibration_filename.setText(date+(source or "Current four-point test"))
            self.calibration_filename.setToolTip(source)
        else:
            self.calibration_label.setText("Load a saved CSV or record levelling points")
            self.calibration_label.setStyleSheet("")
            self.calibration_label.setToolTip("")
            self.calibration_filename.clear()
            self.calibration_filename.setToolTip("")
        self.hold_btn.setEnabled(armed and state not in ("idle","fault","done"))
        self.floor_btn.setEnabled(armed)
        self.confirm_btn.setText("Continue to next height")
        self.confirm_btn.setEnabled(armed and state=="next_level")
        m=armed and state=="manual_measure"
        for w in self.manual_top.values():w.setEnabled(m)
        self.record_btn.setEnabled(m);self.skip_btn.setEnabled(m)
        if self.twin:self.fill_sim_btn.setEnabled(m)
        for i,w in enumerate(self.sent_labels):
            w.setText(str(self.sent[i]) if c and c.transmit else "—")
        for i,w in enumerate(self.actual_labels):
            w.setText(str(self.last_actual[i]) if armed and self.last_actual is not None else "—")
        self.feedback.setText("Offline — no Festo readback" if self.twin and not self.owner.twin_ip else
                              "Readback fresh (advisory)" if armed and self.last_actual is not None else "Pressure readback unavailable (advisory)")
        if c:
            prefix="ARMED" if armed else "FAULT / STOPPED" if self.latched else "DISARMED"
            self.status.setText(("TWIN — " if self.twin else "")+prefix+" — "+c.status)
            if c.mode=="level" and state=="fault":
                self.level_progress.setText("STOPPED | Save test CSVs or return to parked position")
            elif c.mode=="distance" and state=="fault":
                self.level_progress.setText(f"STOPPED | point {c.level_index+1}/{len(c.targets)} | Save test CSVs or return to parked position")
                self.distance_details.setText(c.status)
            elif c.mode=="distance" and c.targets:
                i=max(0,min(c.level_index,len(c.targets)-1))
                target=c.targets[i]
                self.level_progress.setText(f"Distance {i+1}/{len(c.targets)} | {c.direction} | target {target:.1f} mm | outside tolerance: {c.distance_failures} points")
                if c.action in ("return","distance_return","scout_return"):
                    self.distance_details.setText(c.status)
                else:
                    err=(f"{c.last_sample.height-target:+.2f} mm" if c.last_sample is not None else "—")
                    self.distance_details.setText(
                        f"Adjustment {c.distance_count}/{c.cfg.distance_adjustments} · Height error: {err}\n"
                        f"Phase: {c.action.replace('_',' ')} · {c.distance_failures} points outside tolerance")
                self.level_progress.setToolTip(c.distance_seed_source)
            elif c.mode=="dtop":
                if state=="fault" or state=="held":
                    self.level_progress.setText(f"D-to-P stopped | {len(c.dtop_results)} recorded | Save test CSVs")
                elif c.action in ("dtop_return","return") or state=="done":
                    self.level_progress.setText(c.status)
                else:
                    self.level_progress.setText(f"D-to-P {c.level_index+1}/{len(c.targets)} | {c.direction} | target {c.targets[c.level_index]:g} mm | {c.dtop_failures} outside tolerance")
                self.level_progress.setToolTip(c.status)
            elif c.mode=="range":
                if c.range_result is not None:
                    h,p,reason=c.range_result
                    self.level_progress.setText(f"Range check | {h:.1f} mm at {p} mbar | "+("returning" if c.state=="waiting" else c.state))
                    self.level_progress.setToolTip(reason)
                else:
                    phase={"scout_ramp":"Continuous ascent","scout_peak":"Peak observation","scout_descent":"Checking downward response"}.get(c.action,c.state)
                    self.level_progress.setText("Range check | "+phase)
                    self.level_progress.setToolTip(c.status)
            elif c.mode=="level" and c.end_height is None:
                onset=(f" | Onset {c.scout_onset[0]:.1f} mm @ {c.scout_onset[1]} mbar" if c.scout_onset else "")
                phase={"scout_ramp":"Continuous ascent","scout_peak":"Peak observation","scout_descent":"Checking downward response"}.get(c.action,"Range discovery")
                self.level_progress.setText(phase+" before level 1"+onset)
                self.level_progress.setToolTip(c.status)
            elif c.mode=="level" and c.action=="scout_return":
                self.level_progress.setText("Range found — returning to parked before level 1")
                self.level_progress.setToolTip(c.status)
            elif c.targets:
                targets=", ".join(f"{h:.1f}" for h in c.targets)
                active=f"Level {c.level_index+1}/4, target {c.targets[c.level_index]:.1f} mm | " if c.level_index>=0 else ""
                self.level_progress.setText(active+f"End {c.end_height:.1f} mm; targets {targets} mm")
                self.level_progress.setToolTip(c.end_reason)
            else:self.level_progress.setText(f"{c.mode}: {c.action}, cycle {c.cycle or '—'}")
        if not c or c.mode!="distance":
            self.distance_details.setText("No distance sweep in progress")
        if c and c.range_result is not None:
            h,p,reason=c.range_result
            onset=(f"First lift {c.scout_onset[0]:.1f} mm at {c.scout_onset[1]} mbar. " if c.scout_onset else "")
            self.range_result_label.setText(onset+f"Range result: {h:.1f} mm at {p} mbar — {reason}." +
                (f"\nDescent response: {c.scout_recontact[0]:.1f} mm at {c.scout_recontact[1]} mbar." if c.scout_recontact else ""))
        elif c and c.mode=="range":
            self.range_result_label.setText(c.status)
        else:
            self.range_result_label.setText("Run from parked to check the encoder plateau. Equal pressures; no levelling.")
        self._refresh_level_table()
        self.dtop_page.refresh()
        self._colour_level_progress()
        self._update_save_button()

    def _colour_level_progress(self):
        """Emphasise the actual result, never a green indication in motion."""
        c=self.controller
        color=""
        if self.armed and c.mode=="level":
            result=None
            if c.state=="manual_measure" and c.pending_level is not None:
                result=c.pending_level["result"]
            elif c.state in ("next_level","held") and self.recorded_level is not None:
                if self.recorded_level[:3]==(c,c.run_id,c.level_index):
                    result=self.recorded_level[3]
            if c.state=="fault":color="#b91c1c"
            elif result in ("preferred","acceptable"):
                color="#16803c"
            elif result=="unsuccessful" or c.state=="fault":
                color="#b91c1c"
            elif c.state=="waiting" and c.action not in ("return","distance_return","scout_return"):
                color="#c45a00"
        elif self.armed and c.mode in ("distance","dtop") and c.state=="fault":color="#b91c1c"
        elif self.armed and c.mode=="dtop" and c.state=="waiting":color="#c45a00"
        elif self.armed and c.mode=="range":
            if c.state=="waiting":color="#c45a00"
            elif c.state=="fault":color="#b91c1c"
        style=f"color: {color}; font-weight: bold;" if color else ""
        # Refresh runs at sensor rate; avoid gratuitous style recalculation.
        if self.level_progress.styleSheet()!=style:
            self.level_progress.setStyleSheet(style)
