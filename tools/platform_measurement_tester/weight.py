"""Optional scale. This panel never issues pressure commands."""
import math
import time
from PyQt5 import QtWidgets as Q
from .scale_link import Reader, stamp, FIELDS

META = ["scale_"+k for k in FIELDS] + [
    "scale_source","scale_utc","scale_age_s","platform_mass_kg","total_moving_kg",
    "payload_source","platform_source","payload_capture_utc","platform_capture_utc",
    "payload_cal_gen","platform_cal_gen","payload_measured_kg"]


class Weight(Q.QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.p = owner.pressure
        self.use_usb = not owner.twin or owner.usb_scale
        self.source = "USB" if self.use_usb else "simulated"
        self.reader = self.latest = self.pending = self.used = self.base = None
        self.active = False
        self.changed = self.last = 0
        self.seq = 0
        box = Q.QVBoxLayout(self)
        def line(*widgets):
            layout = Q.QHBoxLayout()
            box.addLayout(layout)
            for w in widgets:
                layout.addWidget(Q.QLabel(w) if isinstance(w,str) else w)
            layout.addStretch()
        self.port = Q.QComboBox()
        self.port.setEditable(True)
        self.port.setMinimumWidth(140)
        self.refresh = Q.QPushButton("Refresh ports")
        self.refresh.clicked.connect(self.ports)
        self.toggle = Q.QPushButton("Connect scale")
        self.toggle.clicked.connect(self.connect_scale)
        self.mass = Q.QDoubleSpinBox()
        self.mass.setRange(0,200)
        self.mass.setSuffix(" kg")
        self.mass.valueChanged.connect(self.change)
        self.fault = Q.QCheckBox("Simulate signal loss")
        self.fault.toggled.connect(self.change)
        if not self.use_usb:
            line("Simulated scale input",self.mass,self.fault,self.toggle)
            line("Adjust the reading manually to rehearse platform contact and load transfer.")
        else:
            line("Real scale USB" if owner.twin else "Scale USB",self.port,self.refresh,self.toggle)
            line("Choose the scale port only. Close Thonny and the standalone logger first.")
        if owner.twin and self.use_usb:
            label = Q.QLabel("Rehearsal: physical weight, simulated motion and pressures. No physical platform output.")
            label.setWordWrap(True)
            box.addWidget(label)
        self.display = Q.QLabel()
        self.display.setStyleSheet("font-size:20px;font-weight:bold")
        self.display.setWordWrap(True)
        self.display.setSizePolicy(Q.QSizePolicy.Ignored,Q.QSizePolicy.Preferred)
        box.addWidget(self.display)
        self.info = owner._fixed_status()
        box.addWidget(self.info)
        self.payload = Q.QPushButton("Capture payload")
        self.apply = Q.QPushButton("Use for test")
        self.payload.clicked.connect(self.capture)
        self.apply.clicked.connect(self.use)
        self.saved = Q.QLabel()
        line(self.payload,self.saved,self.apply)
        self.summary = Q.QLabel()
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.platform = Q.QCheckBox("Manual platform weighing (rehearsal)" if owner.twin else "Manual platform weighing")
        box.addWidget(self.platform)
        note = Q.QLabel("Set payload to zero before arming. Use Pressure Control → Pressure for manual moves. "
                        "Keep everyone clear. Use independent mechanical support and isolation for scale placement and removal. "
                        "Verify full transfer independently. Stable readings alone cannot establish it.")
        if owner.twin:
            note.setText("Set payload to zero and use the simulated manual pressure controls. "
                         "Use a test load to represent the platform mass. Results from this rehearsal "
                         "must not be used as measured platform mass.")
        note.setWordWrap(True)
        box.addWidget(note)
        self.confirm = Q.QCheckBox("Confirm simulated full transfer" if owner.twin else
            "I verified full load transfer and no other support carries weight")
        self.record = Q.QPushButton("Record simulated platform mass" if owner.twin else "Record unloaded platform mass")
        self.record.clicked.connect(self.record_base)
        self.platform.toggled.connect(lambda _: self.confirm.setChecked(False))
        box.addWidget(self.confirm)
        line(self.record,"Requires settled manual hold, stable sensors and scale above 20 kg.")
        self.message = Q.QLabel()
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        box.addStretch()
        self.p.payload.valueChanged.connect(self.manual)
        self.update_sample(time.monotonic(),{})

    def ports(self):
        try:
            from serial.tools.list_ports import comports
            self.port.clear()
            self.port.addItems([x.device for x in comports()])
            self.port.setCurrentIndex(-1)
        except Exception as exc:
            self.message.setText(str(exc))

    def manual(self,*_):
        self.used = None

    def change(self,*_):
        self.changed = time.monotonic()
        self.latest = None
        self.last = 0
        self.confirm.setChecked(False)

    def stop(self):
        if self.reader:
            self.reader.stop.set()
        self.active = False
        self.change()

    def connect_scale(self):
        o = self.owner
        if self.active:
            self.stop()
        else:
            if self.use_usb:
                port = self.port.currentText().strip()
                reserved = []
                if not o.twin:
                    reserved.append(o.iport.currentText())
                    if o.transport.currentText()=="Serial":
                        reserved.append(o.eport.currentText())
                if not port or port.casefold() in [x.strip().casefold() for x in reserved]:
                    self.message.setText("Select a separate scale USB port in Weight.")
                    return
                if self.reader and self.reader.is_alive():
                    self.message.setText("Previous port is closing. Retry shortly.")
                    return
                self.reader = Reader(port)
                self.reader.start()
            self.active = True
            self.change()
        self.message.clear()
        self.toggle.setText("Disconnect scale" if self.active else "Connect scale")
        self.port.setEnabled(not self.active)
        self.refresh.setEnabled(not self.active)

    def sample(self,now):
        if not self.active:
            return "Disconnected", None
        if self.use_usb:
            if self.reader is None:
                return "Waiting",None
            if self.reader.error:
                return self.reader.error,None
            self.latest = self.reader.latest
        elif self.fault.isChecked():
            return "STALE",None
        elif self.latest is None or now-self.last >= .5:
            self.last = now
            self.seq += 1
            self.latest = now,stamp(),dict(seq=self.seq,weight_kg=self.mass.value(),
                noise_kg=0,window_span_kg=0,cal_gen=1,status="STABLE" if now-self.changed>=2 else "WARMING")
        if not self.latest:
            return "Waiting",None
        if now-self.latest[0] > 2:
            return "STALE",None
        return self.latest[2]["status"],self.latest

    def eligible(self,now,avg):
        c = self.p.controller
        status,item = self.sample(now)
        return bool(self.platform.isChecked() and self.owner.recording and self.p.armed
            and c.mode=="manual" and c.state=="held" and c.status=="Manual pressures held"
            and c.cfg.payload==0 and avg.get("stable") and status=="STABLE" and item
            and float(item[2]["weight_kg"])>20)

    def update_sample(self,now,avg):
        state,item = self.sample(now)
        row = item[2] if item else {}
        kg = row.get("weight_kg","")
        value = f"{float(kg):.3f} kg   " if kg!="" else ""
        text = value + state
        self.display.setText(text)
        if hasattr(self,"live_label"):
            self.live_label.setVisible(self.active)
            self.live_label.setText(("USB scale  " if self.use_usb else "Simulated scale  ")+text[:55])
        # Round only the displayed noise; preserve the device value in CSV.
        noise = "—"
        try:
            n = float(row.get("noise_kg",""))
            if math.isfinite(n) and n >= 0:
                noise = f"{n:.2f} kg"  # 0.01 kg = 10 g
        except (TypeError, ValueError):
            pass
        info = ("Noise %s   •   Age %.1f s   •   Calibration %s   %s" %
                (noise,max(0,now-item[0]),row.get("cal_gen",""),row.get("error",""))) if item else ""
        self.info.setText(info)
        self.info.setToolTip(info)
        self.display.setToolTip(text)
        if hasattr(self,"live_label"):
            self.live_label.setToolTip(text)
        self.payload.setEnabled(bool(item and state=="STABLE" and 0<=float(kg)<=100
            and not self.p.armed and not self.platform.isChecked()))
        self.saved.setText(f"{self.pending[0]:.3f} kg captured" if self.pending else "No capture")
        self.apply.setEnabled(bool(self.pending and not self.p.armed and not self.platform.isChecked()))
        b = self.base[0] if self.base else 40
        v = self.p.payload.value()
        platform_label = "Rehearsal platform" if self.owner.twin else "Platform"
        self.summary.setText(f"{platform_label} {b:.2f} kg ({'recorded' if self.base else 'assumed'})    "
            f"Test payload {v:.1f} kg    Total {b+v:.2f} kg    D-to-P retains 40 kg tare")
        ok = self.eligible(now,avg)
        if not ok:
            self.confirm.setChecked(False)
        self.confirm.setEnabled(ok)
        self.record.setEnabled(ok and self.confirm.isChecked())

    def capture(self):
        state,item = self.sample(time.monotonic())
        if item and state=="STABLE" and not self.p.armed and not self.platform.isChecked():
            kg = float(item[2]["weight_kg"])
            if 0<=kg<=100:
                self.pending = kg,item[1],item[2]["cal_gen"]
                self.message.setText("Captured. Use for test applies the value to 0.1 kg.")

    def use(self):
        if self.pending and not self.p.armed and not self.platform.isChecked():
            self.p.payload.setValue(round(self.pending[0],1))
            self.used = self.pending
            self.message.setText("Payload applied. Review any loaded calibration before arming.")

    def record_base(self):
        now = time.monotonic()
        row = self.owner._row(now,True)
        if not self.confirm.isChecked() or not self.eligible(now,row):
            return
        _,utc,data = self.latest
        old = self.base
        self.base = float(data["weight_kg"]),utc,data["cal_gen"]
        row.update(self.p.meta(now))
        if row.get("scale_utc") != utc or row.get("scale_status") != "STABLE":
            self.base = old
            self.message.setText("Reading changed during capture. Try again.")
            return
        row["kind"] = "platform_mass"
        try:
            self.owner.recording.snapshot(row)
        except Exception as exc:
            self.base = old
            self.message.setText("Cannot save mass: "+str(exc))
            return
        self.confirm.setChecked(False)
        self.message.setText("Rehearsal mass saved (simulated platform)." if self.owner.twin else
                             "Platform mass saved in snapshots. Use manual controls for clearance before removal.")

    def meta(self,now):
        state,item = self.sample(now)
        result = dict(scale_status=state,scale_source=self.source)
        if item:
            result.update({"scale_"+k:v for k,v in item[2].items()})
            result.update(scale_utc=item[1],scale_age_s=round(max(0,now-item[0]),3))
        if not self.active:
            result["scale_source"] = ""
        source = self.source
        base = self.base[0] if self.base else 40
        result.update(platform_mass_kg=base,total_moving_kg=base+self.p.payload.value(),
            platform_source=source if self.base else "assumed",payload_source=source if self.used else "manual")
        for prefix,cap in (("platform",self.base),("payload",self.used)):
            if cap:
                result[prefix+"_capture_utc"] = cap[1]
                result[prefix+"_cal_gen"] = cap[2]
        if self.used:
            result["payload_measured_kg"] = self.used[0]
        return result
