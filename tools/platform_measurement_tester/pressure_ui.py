"""Qt front-end for the direct-pressure engineering tester."""
from pathlib import Path
import time
from PyQt5 import QtCore, QtWidgets as Q
from .pressure import Controller, Settings, Sample, FL, ZERO, corrected_manual, slew
from .festo_link import DEFAULT_IP, FestoLink
from .distance import level_span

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
     "distance_height_error_mm","distance_height_tol_mm","distance_level_tol_mm",
     "distance_adjustment_count","distance_seed_source","pressure_test_run","calibration_run"] + [f"distance_seed_mbar_{i}" for i in range(6)]


def sample(row):
    if row["skew_s"]=="":
        return None
    try:
        return Sample(float(row["encoder_height_mm"]),float(row["roll_delta_deg"]),
                      float(row["pitch_delta_deg"]),bool(row["stable"]))
    except (ValueError,TypeError):
        return None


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
        grid=Q.QGridLayout(self.config_box); self.inputs={}
        options=[
            ("ceiling","Ceiling (mbar)",100,6000,6000,0),("step","Step (mbar)",10,1000,100,0),
            ("cycles","Sweep cycles",1,50,5,0),("slew","Slew (mbar/s)",50,6000,300,0),
            ("dwell","Min dwell (s)",1,60,5,1),("timeout","Settle timeout (s)",5,180,45,1),
            ("low","Low height (mm)",5,150,20,1),("approx_end","Expected end (mm)",30,350,205,1),
            ("end_band","Endpoint band (mm)",2,50,10,1),("margin","Contact margin (mm)",.5,30,5,1),
            ("flat","Plateau Δ (mm)",.05,.5,.2,2),("tilt_limit","Tilt bound (°)",.3,10,5,1),
            ("probe","Probe (mbar)",10,200,50,0),("trim_limit","Max trim (mbar)",50,1500,500,0),
            ("correction","Max trim step (mbar)",10,500,100,0),("preferred_time","±0.1° time (s)",10,300,90,0),
            ("relaxed_time","±0.2° extra (s)",10,300,60,0),("plate","Plate offset (mm)",0,30,6,1),
            ("seated_contact","Parked contact gap (mm)",0,100,0,1),("target_roll","Level roll ref. (°)",-15,15,0,2),
            ("target_pitch","Level pitch ref. (°)",-15,15,0,2),
            ("distance_low_step","Distance step 10–30 mm",1,50,5,1),
            ("distance_mid_step","Distance step 30–100 mm",1,50,10,1),
            ("distance_high_step","Distance step above 100 mm",1,50,10,1),
            ("distance_height_tol","Distance height target (mm)",.2,2,1,1),
            ("distance_level_tol","Distance level spread (mm)",.5,3,2,1),
            ("distance_adjustments","Max distance adjustments",2,30,12,0),
        ]
        for i,(key,label,lo,hi,default,dec) in enumerate(options):
            row,col=divmod(i,3);col*=2
            w=self._spin(lo,hi,default,dec);self.inputs[key]=w
            grid.addWidget(Q.QLabel(label),row,col);grid.addWidget(w,row,col+1)
        pg=Q.QGroupBox("Pressures (mbar)");layout.addWidget(pg);p=Q.QGridLayout(pg)
        for j,name in enumerate(("Channel","Manual target","Sweep ratio","Last sent","Readback (optional)")):
            p.addWidget(Q.QLabel(name),0,j)
        self.manual=[];self.ratios=[];self.sent_labels=[];self.actual_labels=[]
        for i in range(6):
            label=f"{i}"+(" · FL" if i==FL else " · FR" if i==0 else "")
            p.addWidget(Q.QLabel(label),i+1,0)
            m=self._spin(0,6000,0);r=self._spin(.1,3,1,3)
            if i==FL:r.setEnabled(False)
            self.manual.append(m);self.ratios.append(r)
            p.addWidget(m,i+1,1);p.addWidget(r,i+1,2)
            for j,arr in ((3,self.sent_labels),(4,self.actual_labels)):
                w=self.owner._readout(8);arr.append(w);p.addWidget(w,i+1,j)
        self.feedback=self.owner._fixed_status("No Festo pressure response required")
        p.addWidget(self.feedback,7,0,1,5)
        ctl=Q.QHBoxLayout();layout.addLayout(ctl)
        for attr,label,fn in (
            ("manual_btn","Apply manual",self._manual),
            ("sweep_btn","Start pressure sweep",lambda:self._start("sweep")),
            ("level_btn","Start 4-point levelling",lambda:self._start("level")),
            ("distance_btn","Start levelled distance sweep",lambda:self._start("distance")),
        ):
            b=Q.QPushButton(label);b.clicked.connect(fn);setattr(self,attr,b);ctl.addWidget(b)
        controls=Q.QHBoxLayout();layout.addLayout(controls)
        self.calibration_label=self.owner._fixed_status("Distance sweep needs four-point levelling")
        controls.addWidget(self.calibration_label,1)
        for attr,label,fn in (("hold_btn","Hold / abort test",self._hold),("floor_btn","Return to parked position",self._floor)):
            b=Q.QPushButton(label);b.clicked.connect(fn);setattr(self,attr,b);controls.addWidget(b)
        lg=Q.QGroupBox("Levelling result and manual top-of-checker-plate heights");layout.addWidget(lg)
        g=Q.QGridLayout(lg)
        self.level_progress=self.owner._fixed_status("No level test")
        g.addWidget(self.level_progress,0,0,1,4)
        self.height_label=self.owner._readout(10,True);self.roll_label=self.owner._readout(9);self.pitch_label=self.owner._readout(9)
        for j,(desc,w) in enumerate((("FL lift (mm)",self.height_label),("Roll Δ (°)",self.roll_label),("Pitch Δ (°)",self.pitch_label))):
            g.addWidget(Q.QLabel(desc),1,j*2);g.addWidget(w,1,j*2+1)
        self.spread_label=self.owner._readout(9)
        g.addWidget(Q.QLabel("Level spread est. (mm)"),0,4)
        g.addWidget(self.spread_label,0,5)
        self.manual_top={}
        self.corrected_labels={}
        for j,pt in enumerate(("FL","FR","RC")):
            w=Q.QLineEdit();w.setPlaceholderText("floor to top (mm)");self.manual_top[pt]=w
            w.textChanged.connect(self._manual_preview)
            g.addWidget(Q.QLabel(pt+" top"+(" (optional)" if pt=="FL" else "")),2,j*2)
            g.addWidget(w,2,j*2+1)
            label=self.owner._fixed_status("Contact: —")
            self.corrected_labels[pt]=label;g.addWidget(label,3,j*2,1,2)
        self.confirm_btn=Q.QPushButton("Confirm parked position / continue");self.confirm_btn.clicked.connect(self._continue)
        self.record_btn=Q.QPushButton("Record manual measurements");self.record_btn.clicked.connect(lambda:self._record(False))
        self.skip_btn=Q.QPushButton("Skip manual measurements");self.skip_btn.clicked.connect(lambda:self._record(True))
        for j,b in enumerate((self.confirm_btn,self.record_btn,self.skip_btn)):g.addWidget(b,4,2*j,1,2)
        if self.twin:
            self.fill_sim_btn=Q.QPushButton("Fill simulated manual heights")
            self.fill_sim_btn.clicked.connect(self._fill_simulated)
            g.addWidget(self.fill_sim_btn,5,0,1,6)
        layout.addStretch()
        for w in self.inputs.values():w.valueChanged.connect(self._summary)
        self._summary()
        self._refresh()

    def _summary(self,*_):
        x={k:w.value() for k,w in self.inputs.items()}
        self.config_summary.setText(f"Ceiling {x['ceiling']} mbar | Step {x['step']} mbar | "
                                    f"Cycles {x['cycles']} | Expected end {x['approx_end']:g} mm | Plate {x['plate']:g} mm")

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
                     " All measurements are synthetic. Arm starts recording." if self.twin else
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
            if mode=="distance":
                c=self.controller
                if self.owner.points is None:
                    raise ValueError("Apply verified measurement coordinates in Setup before arming")
                if not c.calibration:
                    raise ValueError("Complete the four-point levelling test first")
                high=min(c.calibration[-1][0],c.calibration_ceiling-1)
                message=(f"Run an automatic ascending and descending distance sweep from 10 to {high:.1f} mm "
                         f"using {len(c.calibration)} qualified anchors for {c.cfg.payload:g} kg? "
                         "No manual measurement pauses. Confirm parked position, same payload, "
                         "encoder contact/range, exclusion of people and equipment and independent E-stop readiness."
                         if not self.twin else
                         f"Run simulated automatic ascending and descending distance sweep from 10 to {high:.1f} mm?")
                if Q.QMessageBox.question(self,"Start distance sweep",message,
                    Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)!=Q.QMessageBox.Yes:return
                now,s,avg=self._samples()
            self.controller.start(mode,now,avg)
            for w in self.manual_top.values():w.clear()
        except ValueError as ex:self.owner._notice(str(ex))
        self._refresh()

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
        reseat=self.controller.state=="reseat"
        message=(("Confirm the simulated platform is at the parked position." if reseat else "Continue to the next simulated height?")
                 if self.twin else ("Confirm the platform is at the parked position and the encoder still follows it."
                 if reseat else "Confirm the manual measurement is complete, all people and equipment are clear, and movement to the next height is intended."))
        if Q.QMessageBox.question(self,"Confirm parked position" if reseat else "Confirm next height",message,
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
            self.controller.record_manual(now,s,avg,values,skip)
            self._write_events(now,self.owner._row(now),self.owner._row(now,True))
            for w in self.manual_top.values():w.clear()
        except (OSError,ValueError) as ex:
            self.owner._notice(f"Manual record: {ex}")
            if isinstance(ex,OSError):self.storage_fault(ex)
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
        if not self.armed:return {}
        c=self.controller
        d=dict(payload_kg=c.cfg.payload,pressure_mode=c.mode,pressure_state=c.state,
               pressure_action=c.action,pressure_direction=c.direction,pressure_cycle=c.cycle or "",
               pressure_test_run=c.run_id or "",calibration_run=c.calibration_run if c.mode=="distance" else "",
               pressure_nominal_mbar=c.nominal,pressure_level=c.level_index+1 if c.level_index>=0 else "",
               pressure_target_height_mm=0 if c.action in ("return","distance_return","scout_return") else
               c.targets[c.level_index] if 0<=c.level_index<len(c.targets) else "",
               pressure_status=c.status,contact_endpoint_mm=c.end_height if c.end_height is not None else "",
               contact_endpoint_reason=c.end_reason,contact_range_ceiling_mm=c.contact_ceiling,
               plate_thickness_mm=c.cfg.plate,seated_contact_mm=c.cfg.seated_contact,
               parked_contact_mm=c.cfg.seated_contact,
               distance_height_tol_mm=c.cfg.distance_height_tol,distance_level_tol_mm=c.cfg.distance_level_tol,
               level_target_roll_deg=c.cfg.target_roll,level_target_pitch_deg=c.cfg.target_pitch)
        if c.mode=="distance":
            d.update(distance_seed_source=c.distance_seed_source,distance_adjustment_count=c.distance_count)
            d.update({f"distance_seed_mbar_{i}":v for i,v in enumerate(c.distance_seed)})
            if c.last_sample is not None and 0<=c.level_index<len(c.targets):
                target=0 if c.action in ("return","distance_return") else c.targets[c.level_index]
                d["distance_height_error_mm"]=c.last_sample.height-target
        if c.last_sample is not None:
            d["estimated_level_span_mm"]=c.predicted_level_span(c.last_sample)
            d["encoder_contact_status"]="near limit / unverified" if c.last_sample.height>=c.contact_ceiling else "within configured range"
        if c.transmit:d.update({f"command_mbar_{i}":v for i,v in enumerate(self.sent)})
        d.update({f"goal_mbar_{i}":v for i,v in enumerate(c.goal)})
        actual=self.link.actual(now)
        if actual is not None:d.update({f"read_mbar_{i}":v for i,v in enumerate(actual)})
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
                words=slew(self.sent,c.goal,c.cfg.slew*.05)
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
        qualified=len(c.calibration) if c and armed else 0
        self.distance_btn.setEnabled(self.sweep_btn.isEnabled() and qualified>=2 and self.owner.points is not None)
        if qualified>=2:
            self.calibration_label.setText(f"{qualified}/4 anchors; distance range 10–{min(c.calibration[-1][0],c.calibration_ceiling-1):.1f} mm")
        else:self.calibration_label.setText("Distance sweep needs completed four-point levelling")
        self.hold_btn.setEnabled(armed and state not in ("idle","fault","done"))
        self.floor_btn.setEnabled(armed)
        self.confirm_btn.setText("Continue to next height" if state=="next_level" else "Confirm parked position / continue")
        self.confirm_btn.setEnabled(armed and state in ("reseat","next_level"))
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
            if c.mode=="distance" and c.targets:
                i=max(0,min(c.level_index,len(c.targets)-1))
                self.level_progress.setText(f"Distance {i+1}/{len(c.targets)} | {c.direction} | target {c.targets[i]:.1f} mm | outside tolerance {c.distance_failures}")
                self.level_progress.setToolTip(c.distance_seed_source)
            elif c.targets:
                targets=", ".join(f"{h:.1f}" for h in c.targets)
                active=f"Level {c.level_index+1}/4, target {c.targets[c.level_index]:.1f} mm | " if c.level_index>=0 else ""
                self.level_progress.setText(active+f"End {c.end_height:.1f} mm; targets {targets} mm")
                self.level_progress.setToolTip(c.end_reason)
            else:self.level_progress.setText(f"{c.mode}: {c.action}, cycle {c.cycle or '—'}")
