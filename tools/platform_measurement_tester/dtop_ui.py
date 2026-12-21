"""Independent direct D-to-P validation tab and settled-point review."""
import csv
import math
from pathlib import Path
from PyQt5 import QtCore, QtGui, QtWidgets as Q

from .dtop_validation import read_table, make_plan, TARE_KG
from .saved_runs import default_capture_dir


META_FIELDS=("dtop_file","dtop_sha256","dtop_geometry","dtop_tare_kg",
             "dtop_equivalent_load_kg","dtop_stop_height_mm","dtop_branch")
RESULT_FIELDS=("dtop_mean_height_mm","dtop_mean_error_mm","dtop_min_height_mm",
               "dtop_fl_mm","dtop_fr_mm","dtop_rc_mm","dtop_spread_mm")
DTOP_FIELDS=list(META_FIELDS+RESULT_FIELDS)+[f"dtop_contraction_mm_{i}" for i in range(6)]


def event_fields(e):
    data={k:e.get(k,"") for k in META_FIELDS+RESULT_FIELDS}
    cs=e.get("dtop_compressions",())
    data.update({f"dtop_contraction_mm_{i}":cs[i] if len(cs)==6 else "" for i in range(6)})
    return data


class ResultPlot(Q.QWidget):
    def __init__(self, rows, error=False):
        super().__init__()
        self.rows=rows;self.error=error
        self.setMinimumSize(420,205)

    def paintEvent(self,event):
        p=QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.Antialiasing)
        pal=self.palette(); ink=pal.color(QtGui.QPalette.Text)
        p.fillRect(self.rect(),pal.color(QtGui.QPalette.Base))
        p.setPen(ink)
        p.drawText(10,18,"Mean lift error (mm)" if self.error else "Mean lift vs target (mm)")
        r=QtCore.QRectF(65,34,max(10,self.width()-87),max(10,self.height()-74))
        xs=[z["target"] for z in self.rows]
        ys=[z["error" if self.error else "mean"] for z in self.rows]
        if not xs:
            p.drawText(r,QtCore.Qt.AlignCenter,"No settled readings");return
        x0,x1=min(xs),max(xs)
        if x1<=x0:x1=x0+1
        ideal=[0.] if self.error else [x0,x1]
        lo,hi=min(ys+ideal),max(ys+ideal);pad=max(.5,(hi-lo)*.08)
        lo-=pad;hi+=pad
        def xy(x,y):return QtCore.QPointF(r.left()+(x-x0)/(x1-x0)*r.width(),r.bottom()-(y-lo)/(hi-lo)*r.height())
        for i in range(5):
            y=lo+(hi-lo)*i/4; pos=xy(x0,y)
            p.setPen(pal.color(QtGui.QPalette.Midlight));p.drawLine(pos,xy(x1,y))
            p.setPen(ink);p.drawText(QtCore.QRectF(0,pos.y()-9,60,18),QtCore.Qt.AlignRight|QtCore.Qt.AlignVCenter,f"{y:.1f}")
            x=x0+(x1-x0)*i/4;pos=xy(x,lo)
            p.drawText(QtCore.QRectF(pos.x()-24,r.bottom()+2,48,18),QtCore.Qt.AlignHCenter,f"{x:g}")
        p.drawText(QtCore.QRectF(r.left(),r.bottom()+20,r.width(),18),QtCore.Qt.AlignCenter,"Target lift (mm)")
        p.setPen(QtGui.QPen(ink,1,QtCore.Qt.DashLine))
        p.drawLine(xy(x0,0 if self.error else x0),xy(x1,0 if self.error else x1))
        for direction,color in (("up","#2777cc"),("down","#cb7425")):
            pts=[xy(z["target"],z["error" if self.error else "mean"]) for z in self.rows if z["direction"]==direction]
            p.setPen(QtGui.QPen(QtGui.QColor(color),2))
            if len(pts)>1:p.drawPolyline(QtGui.QPolygonF(pts))
            for pt in pts:p.drawEllipse(pt,2.8,2.8)
        p.end()


class ResultsDialog(Q.QDialog):
    def __init__(self,parent,rows,title):
        super().__init__(parent)
        self.setWindowTitle("D-to-P validation results")
        self.resize(920,720)
        l=Q.QVBoxLayout(self)
        label=Q.QLabel(title);label.setWordWrap(True);l.addWidget(label)
        if rows:
            mae=sum(abs(x["error"]) for x in rows)/len(rows)
            rms=math.sqrt(sum(x["error"]**2 for x in rows)/len(rows))
            outside=sum(x["status"]!="within tolerance" for x in rows)
            l.addWidget(Q.QLabel(f"{len(rows)} settled points · Mean absolute error {mae:.2f} mm · RMS {rms:.2f} mm · {outside} outside tolerance"))
        table=Q.QTableWidget(len(rows),9)
        table.setHorizontalHeaderLabels(["Target","Branch","FL measured","FR est.","Rear est.","Mean","Error","Spread","Result"])
        table.setEditTriggers(Q.QAbstractItemView.NoEditTriggers)
        table.verticalHeader().hide()
        for i,z in enumerate(rows):
            vals=[f"{z['target']:.1f}",z["direction"]]+[f"{z[k]:+.2f}" for k in ("fl","fr","rc","mean","error","spread")]+[z["status"]]
            for j,v in enumerate(vals):
                item=Q.QTableWidgetItem(v)
                if j==8:item.setForeground(QtGui.QColor("#16803c" if z["status"]=="within tolerance" else "#b45309"))
                table.setItem(i,j,item)
        table.horizontalHeader().setSectionResizeMode(Q.QHeaderView.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        l.addWidget(table,1)
        legend=Q.QLabel("Blue: ascending · Orange: descending · Dashed: ideal")
        l.addWidget(legend)
        plots=Q.QHBoxLayout();plots.addWidget(ResultPlot(rows));plots.addWidget(ResultPlot(rows,True));l.addLayout(plots)
        l.addWidget(Q.QLabel("FR/rear and mean/spread are estimates relative to the parked sensor datum, not absolute floor clearance."))
        close=Q.QDialogButtonBox(Q.QDialogButtonBox.Close)
        close.rejected.connect(self.reject);l.addWidget(close)


class DtopPage(Q.QWidget):
    def __init__(self, host):
        super().__init__();self.host=host
        self.table=None;self.directory=Path(__file__).with_name("examples") if Path(__file__).with_name("examples").is_dir() else default_capture_dir()
        self.rows=[]; self.result_title=""
        l=Q.QVBoxLayout(self);l.setContentsMargins(6,5,6,5);l.setSpacing(5)
        box=Q.QGroupBox("D-to-P file — direct, uncorrected validation")
        a=Q.QVBoxLayout(box)
        self.file_label=Q.QLabel("No D-to-P CSV loaded");self.file_label.setWordWrap(True)
        self.file_label.setSizePolicy(Q.QSizePolicy.Ignored,Q.QSizePolicy.Preferred)
        self.open_btn=Q.QPushButton("Open D-to-P CSV…"); self.open_btn.clicked.connect(self.open)
        a.addWidget(self.open_btn);a.addWidget(self.file_label)
        self.load_label=Q.QLabel();self.load_label.setWordWrap(True);a.addWidget(self.load_label)
        l.addWidget(box)
        settings=Q.QGroupBox("Sweep range · ascending then descending")
        grid=Q.QGridLayout(settings)
        self.start=host._spin(10,350,10,1);self.end=host._spin(10,350,30,1);self.stop=host._spin(11,350,45,1)
        for j,(label,widget) in enumerate((("Start (mm)",self.start),("End (mm)",self.end),("Stop at actual FL lift (mm)",self.stop))):
            grid.addWidget(Q.QLabel(label),0,j);grid.addWidget(widget,1,j)
        self.clearance=Q.QCheckBox("Include 15.5 mm clearance point if in range");self.clearance.setChecked(True)
        grid.addWidget(self.clearance,2,0,1,3)
        self.steps_label=Q.QLabel();self.steps_label.setWordWrap(True);grid.addWidget(self.steps_label,3,0,1,3)
        l.addWidget(settings)
        self.status=Q.QLabel("Select a table; no four-point calibration required.");self.status.setWordWrap(True);l.addWidget(self.status)
        r=Q.QHBoxLayout()
        self.preview_btn=Q.QPushButton("Preview commands…");self.preview_btn.clicked.connect(self.preview)
        self.start_btn=Q.QPushButton("Start D-to-P validation sweep");self.start_btn.clicked.connect(self.run)
        r.addWidget(self.preview_btn);r.addWidget(self.start_btn);l.addLayout(r)
        r=Q.QHBoxLayout()
        self.results_btn=Q.QPushButton("View latest results…");self.results_btn.clicked.connect(self.show_results)
        self.saved_btn=Q.QPushButton("Open saved validation results…");self.saved_btn.clicked.connect(self.open_results)
        r.addWidget(self.results_btn);r.addWidget(self.saved_btn);l.addLayout(r);l.addStretch()
        for w in (self.start,self.end,self.stop):w.valueChanged.connect(lambda *_:self.refresh())

    def _notify(self,message):
        self.status.setText(message);self.host.owner._notice(message)

    def open(self):
        if not self.open_btn.isEnabled():return
        path,_=Q.QFileDialog.getOpenFileName(self,"Open D-to-P table",str(self.directory),"CSV files (*.csv)",options=Q.QFileDialog.DontUseNativeDialog)
        if not path:return
        if not self.open_btn.isEnabled():return
        try:
            table=read_table(path)
        except (OSError,ValueError) as ex:
            self._notify(f"Cannot load D-to-P CSV: {ex}")
            Q.QMessageBox.warning(self,"Cannot load D-to-P CSV",str(ex));return
        self.table=table;self.directory=Path(path).parent
        self._notify("Table loaded; no motion. Review range and preview or start.")
        self.refresh()

    def plan(self):
        if self.table is None:raise ValueError("Select a D-to-P CSV first")
        if read_table(self.table.path)!=self.table:raise ValueError("D-to-P CSV changed on disk; reopen it")
        c=self.host.controller if self.host.armed else None
        cfg=c.cfg if c else self.host.settings()
        ceiling=None
        if c and c.range_result is not None:
            ceiling=c.range_result[0]-cfg.margin
        return make_plan(self.table,cfg,self.start.value(),self.end.value(),self.stop.value(),self.clearance.isChecked(),
                         offline=self.host.twin or not self.host.live,observed_ceiling=ceiling)

    def preview(self):
        try:
            plan=self.plan()
        except (OSError,ValueError,ImportError) as ex:self._notify(f"Preview failed: {ex}");return
        d=Q.QDialog(self);d.setWindowTitle("D-to-P commands — preview only");d.resize(850,550)
        l=Q.QVBoxLayout(d);label=Q.QLabel(f"{plan.table.name}\n{plan.payload:g} kg payload · {plan.equivalent_load:.3f} kg/muscle · {plan.geometry}\n"
                                           f"{len(plan.points)} points; stop at actual lift {plan.stop_height:g} mm. No output.")
        label.setWordWrap(True);l.addWidget(label)
        t=Q.QTableWidget(len(plan.points),8);t.setHorizontalHeaderLabels(["Branch","Target mm"]+[f"CH{i} mbar" for i in range(6)])
        t.setEditTriggers(Q.QAbstractItemView.NoEditTriggers)
        for i,pt in enumerate(plan.points):
            for j,v in enumerate([pt.direction,f"{pt.height:g}"]+list(pt.words)):
                t.setItem(i,j,Q.QTableWidgetItem(str(v)))
        t.horizontalHeader().setSectionResizeMode(Q.QHeaderView.Stretch);l.addWidget(t)
        b=Q.QDialogButtonBox(Q.QDialogButtonBox.Close);b.rejected.connect(d.reject);l.addWidget(b);d.exec_()

    def run(self):
        if not self.host.armed or not self.start_btn.isEnabled():return
        try:
            plan=self.plan()
            if self.host.owner.points is None:raise ValueError("Apply FL/FR/rear measurement geometry in Setup")
            message=(f"{plan.table.name}\n{plan.payload:g} kg payload; {len(plan.points)} uncorrected points. "
                     f"Actual-lift stop {plan.stop_height:g} mm; pressure ceiling {plan.ceiling} mbar.\n"
                     "Both branches; no height or levelling correction. "
                     + ("Offline/synthetic data only." if self.host.twin else
                        "Confirm the actual ballast, parked datum, verified encoder travel/contact margin, unoccupied clear area and independent E-stop. Experimental curves are not commissioned."))
            if Q.QMessageBox.question(self,"Start D-to-P validation",message,Q.QMessageBox.Yes|Q.QMessageBox.No,Q.QMessageBox.No)!=Q.QMessageBox.Yes:return
            if not self.host.armed or not self.start_btn.isEnabled() or self.plan()!=plan:
                raise ValueError("Table or test configuration changed; review again")
            now,live,avg=self.host._samples()
            if live is None or abs(live.height)>1:raise ValueError("Confirm fresh parked datum")
            self.host.controller.start_dtop(plan,now,avg)
            self.rows=[];self.result_title=f"{plan.table.name} · {plan.payload:g} kg payload · "+("SIMULATED" if self.host.twin else "PHYSICAL")
            self._notify("Validation running — no pressure corrections.")
        except (OSError,ValueError,ImportError) as ex:self._notify(f"Cannot start validation: {ex}")
        self.host._refresh()

    def refresh(self):
        host=self.host; c=host.controller
        idle=not host.armed or (c.state in ("idle","done") and host.sent==(0,)*6)
        paused=host._can_export_copies()
        self.open_btn.setEnabled(idle);self.preview_btn.setEnabled(idle and self.table is not None)
        self.start_btn.setEnabled(host.armed and idle and self.table is not None and host.owner.points is not None)
        for w in (self.start,self.end,self.stop,self.clearance):w.setEnabled(idle)
        self.results_btn.setEnabled(paused and bool(self.rows));self.saved_btn.setEnabled(paused)
        self.steps_label.setText(f"Step sizes from Test parameters → Sweeps: {host.inputs['distance_low_step'].value():g} / "
                                f"{host.inputs['distance_mid_step'].value():g} / {host.inputs['distance_high_step'].value():g} mm")
        load=(host.payload.value()+TARE_KG)/6
        note=f"40 kg tare · {load:.3f} kg equivalent per muscle"
        if self.table:
            self.file_label.setText(f"{self.table.name} · {len(self.table.loads)} loads · 251 values · 2 branches")
            self.file_label.setToolTip(self.table.path+"\nSHA-256: "+self.table.sha256)
            if not self.table.loads[0]<=load<=self.table.loads[-1]:note+=" · load outside CSV grid: POC clamps to endpoint"
        self.load_label.setText(note)
        if c and c.mode=="dtop" and host.armed and c.state not in ("idle","done"):
            self.status.setText(c.status)

    def show_results(self):
        if self.rows:ResultsDialog(self,list(self.rows),self.result_title).exec_()

    def open_results(self):
        path,_=Q.QFileDialog.getOpenFileName(self,"Open validation pressure steps",str(default_capture_dir()),"CSV files (*.csv)",options=Q.QFileDialog.DontUseNativeDialog)
        if not path:return
        try:
            with open(path,newline="",encoding="utf-8-sig") as f:
                matches=[r for r in csv.DictReader(f) if r.get("kind")=="dtop_step"]
            if not matches:raise ValueError("No D-to-P validation steps in this CSV")
            last=matches[-1]
            rows=[]
            for r in matches:
                if r["pressure_test_run"]!=last["pressure_test_run"]:continue
                z={k:float(r[col]) for k,col in (("target","pressure_target_height_mm"),("fl","dtop_fl_mm"),("fr","dtop_fr_mm"),("rc","dtop_rc_mm"),("mean","dtop_mean_height_mm"),("error","dtop_mean_error_mm"),("spread","dtop_spread_mm"))}
                z.update(direction=r["pressure_direction"],status=r["pressure_status"]);rows.append(z)
            ResultsDialog(self,rows,f"Saved run {last['pressure_test_run']} · {last['dtop_file']} · {last['payload_kg']} kg · {last.get('measurement_source','unknown')}").exec_()
        except (OSError,ValueError,KeyError) as ex:Q.QMessageBox.warning(self,"Cannot open validation results",str(ex))
