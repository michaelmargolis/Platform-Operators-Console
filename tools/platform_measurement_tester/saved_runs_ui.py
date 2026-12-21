"""Non-modal saved-run browser. Reviewing a file never activates it."""
from pathlib import Path
from PyQt5 import QtCore, QtGui, QtWidgets as Q
from .saved_runs import default_capture_dir, fmt, inspect_csv, optional_number, scan_saved_runs, PT


class SavedRunsDialog(Q.QDialog):
    def __init__(self, pressure):
        super().__init__(pressure.window())
        self.pressure = pressure
        self.runs = []
        self.directory = default_capture_dir()
        self.setWindowTitle("Saved four-point calibration runs")
        self.setModal(False)
        self.resize(1060, 715)
        layout = Q.QVBoxLayout(self)
        bar = Q.QHBoxLayout(); layout.addLayout(bar)
        self.folder_btn = Q.QPushButton("Choose folder…")
        self.folder_btn.clicked.connect(self.choose_folder); bar.addWidget(self.folder_btn)
        self.refresh_btn = Q.QPushButton("Refresh folder")
        self.refresh_btn.clicked.connect(self.scan); bar.addWidget(self.refresh_btn)
        self.open_btn = Q.QPushButton("Open CSV…")
        self.open_btn.clicked.connect(pressure._load_calibration); bar.addWidget(self.open_btn)
        self.path = Q.QLineEdit(str(self.directory)); self.path.setReadOnly(True)
        bar.addWidget(self.path, 1)
        self.scan_status = Q.QLabel("Choose a capture folder or open a CSV.")
        self.scan_status.setWordWrap(True); layout.addWidget(self.scan_status)
        self.files = self._table(["Date/time (UTC)", "Payload kg", "Source", "Recorded", "Qualified",
                                  "Max anchor mm", "Result", "File / run"])
        self.files.setMinimumHeight(145)
        self.files.horizontalHeader().setSectionResizeMode(7,Q.QHeaderView.Stretch)
        self.files.currentCellChanged.connect(self.show_run)
        layout.addWidget(self.files, 1)
        self.heading = Q.QLabel("Select a run"); self.heading.setStyleSheet("font-weight:bold;")
        self.heading.setTextFormat(QtCore.Qt.PlainText); self.heading.setWordWrap(True); layout.addWidget(self.heading)
        self.points = self._table(["Point", "Target mm", "Actual mm", "Roll °", "Pitch °", "Est. spread mm",
                                   "Manual tops FL / FR / RC (mm)", "Result"])
        self.points.horizontalHeader().setSectionResizeMode(7,Q.QHeaderView.Stretch)
        self.points.setMinimumHeight(155); layout.addWidget(self.points)
        self.points.currentCellChanged.connect(self.show_point)
        self.detail = Q.QLabel("Select a point to see its recorded pressure and result details.")
        self.detail.setTextFormat(QtCore.Qt.PlainText); self.detail.setWordWrap(True); layout.addWidget(self.detail)
        self.notes = Q.QPlainTextEdit(); self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(130); layout.addWidget(self.notes)
        bar = Q.QHBoxLayout(); layout.addLayout(bar)
        self.eligibility = Q.QLabel(""); self.eligibility.setWordWrap(True); bar.addWidget(self.eligibility,1)
        self.use_btn = Q.QPushButton("Use for distance sweep")
        self.use_btn.clicked.connect(self.use_selected); bar.addWidget(self.use_btn)
        close = Q.QPushButton("Close"); close.clicked.connect(self.hide); bar.addWidget(close)
        self.update_controls()

    def _table(self, labels):
        table = Q.QTableWidget(0,len(labels))
        table.setHorizontalHeaderLabels(labels)
        table.setEditTriggers(Q.QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(Q.QAbstractItemView.SelectRows)
        table.setSelectionMode(Q.QAbstractItemView.SingleSelection)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(Q.QHeaderView.ResizeToContents)
        return table

    def selected(self):
        idx = self.files.currentRow()
        return self.runs[idx] if 0<=idx<len(self.runs) else None

    def choose_folder(self):
        if not self.pressure._can_export_copies(): return
        folder = Q.QFileDialog.getExistingDirectory(self,"Choose saved capture folder",str(self.directory),
                  options=Q.QFileDialog.ShowDirsOnly|Q.QFileDialog.DontUseNativeDialog)
        if folder and self.pressure._can_export_copies():
            self.directory = Path(folder)
            self.scan()

    def scan(self):
        if not self.pressure._can_export_copies(): return
        try:
            runs,errors=scan_saved_runs(self.directory)
            self.path.setText(str(self.directory)); self.path.setToolTip(str(self.directory))
            self.set_runs(runs)
            self.scan_status.setText(f"{len(runs)} four-point run(s) found" +
                (f" · {len(errors)} other/unreadable step file(s); see tooltip" if errors else ""))
            self.scan_status.setToolTip("\n".join(errors))
        except (OSError,ValueError) as ex:
            self.scan_status.setText(f"Cannot scan folder: {ex}")

    def open_file(self, path):
        runs=inspect_csv(path)
        self.path.setText(str(path)); self.path.setToolTip(str(path))
        self.set_runs(sorted(runs, key=lambda r:r.utc, reverse=True))
        self.scan_status.setText(f"{len(runs)} four-point run(s) in this CSV")
        self.scan_status.setToolTip("")

    def set_runs(self, runs):
        previous=self.selected()
        self.runs=runs
        self.files.blockSignals(True)
        self.files.clearContents()
        self.files.setRowCount(len(runs))
        index=0
        for i,r in enumerate(runs):
            if previous and (r.path,r.run)==(previous.path,previous.run):
                index=i
            values=[r.utc.replace("T"," ")[:19] or "—", "—" if r.payload is None else f"{r.payload:g}",
                    r.source or "—", f"{r.recorded}/4", f"{r.qualified}/4", fmt(r.high), r.status,
                    f"{r.path.parent.name}/{r.path.name} (run {r.run})"]
            for j,value in enumerate(values):
                item=Q.QTableWidgetItem(value)
                item.setToolTip(str(r.path)+f"\nRun {r.run}\n"+ "\n".join(r.blocked+r.warnings))
                if j in (4,6):
                    item.setForeground(QtGui.QColor("#b91c1c" if r.blocked else "#16803c" if r.qualified==4 else "#a14a00"))
                self.files.setItem(i,j,item)
        if runs: self.files.selectRow(index); self.files.setCurrentCell(index,0)
        self.files.blockSignals(False)
        self.show_run()

    def show_run(self,*_):
        r=self.selected()
        self.points.setRowCount(0)
        if not r:
            self.heading.setText("No run selected")
            self.notes.clear(); self.detail.clear(); self.update_controls(); return
        self.heading.setText(f"{r.payload:g} kg — " if r.payload is not None else "Unknown payload — ")
        self.heading.setText(self.heading.text()+f"{r.qualified}/4 qualified · {r.recorded}/4 recorded · "
            f"{r.source} {r.output} · highest qualified lift {fmt(r.high)} mm")
        self.points.setRowCount(4)
        colors={"Preferred":"#16803c","Acceptable":"#a14a00","Provisional":"#a14a00",
                "Rejected":"#b91c1c","Invalid":"#b91c1c","Incomplete":"#b91c1c","Pending":"#777777"}
        for i,p in enumerate(r.points):
            row=p.row
            values=[str(p.index),fmt(optional_number(row,"pressure_target_height_mm")),fmt(p.height),
                    fmt(optional_number(row,"roll_delta_deg"),3),fmt(optional_number(row,"pitch_delta_deg"),3),
                    fmt(optional_number(row,"estimated_level_span_mm"),2),
                    " / ".join(fmt(optional_number(row,f"manual_{pt}_top_mm")) for pt in PT),p.state]
            for j,value in enumerate(values):
                item=Q.QTableWidgetItem(value);item.setToolTip(p.detail)
                if j==7:
                    item.setForeground(QtGui.QColor(colors[p.state]))
                    font=item.font();font.setBold(True);item.setFont(font)
                self.points.setItem(i,j,item)
        self.notes.setPlainText("\n".join([f"CSV: {r.path} (run {r.run})",
            f"Observed endpoint: {fmt(r.endpoint)} mm · recorded contact ceiling: {fmt(r.ceiling)} mm",
            "Qualified = recorded and within recorded limits. Activation separately checks current setup/bounds.",
            *("BLOCKED: "+s for s in r.blocked), *("NOTE: "+s for s in r.warnings)]))
        self.points.setCurrentCell(0,0);self.show_point();self.update_controls()

    def show_point(self,*_):
        r=self.selected(); idx=self.points.currentRow()
        if r is None or not 0<=idx<4:
            self.detail.clear();return
        p=r.points[idx]
        words=" / ".join(fmt(optional_number(p.row,f"command_mbar_{i}"),0) for i in range(6))
        self.detail.setText(f"Point {p.index}: {p.detail}\nSent CH0–5 (mbar): {words}")

    def update_controls(self):
        p=self.pressure; r=self.selected()
        paused=p._can_export_copies()
        for b in (self.open_btn,self.refresh_btn,self.folder_btn):
            b.setEnabled(paused)
        issue=p._activation_block(r)
        self.use_btn.setEnabled(not issue)
        self.eligibility.setText(issue or (
            "Physical capture — usable for simulated workflow testing." if p.twin and r.source=="physical"
            else "Simulated capture — simulator use only." if p.twin
            else "Review only. Confirm actual payload before applying."))

    def use_selected(self):
        run=self.selected()
        if run and self.pressure._activate_review(run):
            self.hide()
        self.update_controls()
