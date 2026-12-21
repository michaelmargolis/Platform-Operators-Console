"""Regression tests for independent saved-run review and explicit activation."""
import csv
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.platform_measurement_tester import saved_runs
from tools.platform_measurement_tester.distance import read_calibration, DEFAULT_POINTS
from tools.platform_measurement_tester.pressure import Settings, interpolate_pressure
from tools.platform_measurement_tester.recording import Recording

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox
    from tools.platform_measurement_tester.app import Tester, FIELDS
except ImportError:
    QApplication=None


def row(i, h, pressure, *, run="1", load=83, kind="level", status="preferred", **other):
    return dict(kind=kind, pressure_mode="level", pressure_test_run=run,
        utc=f"2026-12-17T11:{int(run or 0):02d}:{i:02d}+00:00",
        pressure_level=i, pressure_status=status, stable=True,
        pressure_direction="up", pressure_target_height_mm=h,
        measurement_source="physical", output_mode="live", payload_kg=load,
        reference="FL", encoder_sign=-1, encoder_channel=0, axis_map="X,Y,Z",
        geometry=json.dumps(DEFAULT_POINTS), encoder_height_mm=h,
        encoder_contact_status="within configured range",
        contact_endpoint_mm=176, contact_range_ceiling_mm=171,
        contact_endpoint_reason="pressure ceiling; endpoint not established",
        level_target_roll_deg=0, level_target_pitch_deg=0,
        roll_delta_deg=.05, pitch_delta_deg=0, estimated_level_span_mm=.8,
        **{f"command_mbar_{j}":pressure for j in range(6)}, **other)


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fields);writer.writeheader();writer.writerows(rows)
    return path


def read(path, payload, run=None, simulated=False):
    return read_calibration(path,Settings(payload=payload),simulated=simulated,
        points=DEFAULT_POINTS,axis_map="X,Y,Z",channel=0,lookup=interpolate_pressure,run_id=run)


class SavedRunTests(unittest.TestCase):
    def test_complete_partial_and_initial_only_per_run(self):
        with tempfile.TemporaryDirectory() as d:
            path=write(Path(d)/"pressure_steps.csv",[
                row(1,15,1800),row(2,80,3000),row(3,116,3750),row(4,166,4900),
                row(1,18,1850,run="2",load=90,status="unsuccessful"),
                row(2,76,3000,run="2",load=90,status="acceptable"),
                row(3,116,3750,run="2",load=90),
                row(4,160,4800,run="2",load=90,kind="level_result"),
                row(1,20,2000,run="3",load=100,kind="level_result")])
            a,b,c=saved_runs.inspect_csv(path)
            self.assertEqual((a.payload,a.recorded,a.qualified,a.high,a.status),(83,4,4,166,"Complete"))
            self.assertEqual((b.payload,b.recorded,b.qualified,b.high,b.status),(90,3,2,116,"Partial"))
            self.assertEqual([p.state for p in b.points],["Rejected","Acceptable","Preferred","Provisional"])
            self.assertEqual((c.recorded,c.qualified,c.status),(0,0,"Not usable"))
            self.assertEqual(len(read(path,83,"1")["anchors"]),4)
            self.assertEqual(len(read(path,90,"2")["anchors"]),2)
            with self.assertRaises(ValueError):read(path,100,"3")
            with self.assertRaisesRegex(ValueError,"payload"):read(path,83)
            self.assertEqual(len(read(path,90)["anchors"]),2)

    def test_browser_scan_and_corrupt_or_legacy_files(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            write(root/"old"/"pressure_steps.csv",[row(1,22,1800,run=""),row(2,70,3000,run="")])
            write(root/"copy_steps.csv",[row(1,15,1800),row(1,15,1800)])
            write(root/"other"/"pressure_steps.csv",[dict(kind="distance_step",pressure_mode="distance")])
            write(root/"full.csv",[dict(kind="stream",pressure_mode="level")])
            runs,errors=saved_runs.scan_saved_runs(root)
            self.assertEqual(len(runs),2)
            self.assertEqual(len(errors),1)
            self.assertEqual({r.run for r in runs},{"legacy","1"})
            self.assertTrue(next(r for r in runs if r.run=="1").blocked)
            with self.assertRaisesRegex(ValueError,"No four-point"):saved_runs.inspect_csv(root/"full.csv")
            self.assertEqual(len(read(root/"old"/"pressure_steps.csv",83,"legacy")["anchors"]),2)

    def test_filename_independent_discovery_skips_streams(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name in ("pressure_steps(1).csv","relabelled capture.CSV","custom.csv"):
                write(root/name,[row(1,15,1800),row(2,80,3000)])
            write(root/"arbitrary full capture.csv",[dict(row(1,15,1800),kind="stream")])
            write(root/"unrelated.csv",[dict(name="example",value=1)])
            runs,errors=saved_runs.scan_saved_runs(root)
            self.assertEqual({r.path.name for r in runs},{"pressure_steps(1).csv","relabelled capture.CSV","custom.csv"})
            self.assertFalse(errors)

    def test_asymmetric_source_policy(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"capture.csv"
            physical=[row(1,15,1800),row(2,80,3000)]
            write(path,physical)
            live=read(path,83)
            twin=read(path,83,simulated=True)
            self.assertEqual(live,twin)
            self.assertEqual(twin["measurement_source"],"physical")
            synthetic=[dict(r,measurement_source="simulated",output_mode="twin_offline") for r in physical]
            write(path,synthetic)
            self.assertEqual(read(path,83,simulated=True)["measurement_source"],"simulated")
            with self.assertRaisesRegex(ValueError,"simulated data cannot drive"):
                read(path,83)
            write(path,[physical[0],synthetic[1]])
            for mode in (False,True):
                with self.assertRaisesRegex(ValueError,"mixed physical/simulated"):
                    read(path,83,simulated=mode)
            # Even a non-anchor event may contribute endpoint metadata.
            write(path,physical+[dict(synthetic[1],kind="scout_end")])
            for mode in (False,True):
                with self.assertRaisesRegex(ValueError,"mixed physical/simulated"):
                    read(path,83,simulated=mode)
            write(path,[dict(r,measurement_source="") for r in physical])
            for mode in (False,True):
                with self.assertRaises(ValueError):
                    read(path,83,simulated=mode)

    def test_recorded_datum_outlier_is_warning_not_silently_changed(self):
        with tempfile.TemporaryDirectory() as d:
            rows=[row(i,h,p,manual_FL_top_mm=h+b) for i,h,p,b in
                  ((1,15,1800,59),(2,80,3000,58),(3,116,3750,58),(4,166,4900,48))]
            path=write(Path(d)/"pressure_steps.csv",rows)
            run=saved_runs.inspect_csv(path)[0]
            self.assertEqual(run.qualified,4)
            self.assertTrue(any("Point 4 FL" in x for x in run.warnings))
            self.assertEqual(float(run.points[3].row["manual_FL_top_mm"]),214)

    def test_default_capture_directory_and_export_names(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"POC"; module=root/"tools/platform_measurement_tester/saved_runs.py"
            module.parent.mkdir(parents=True)
            with patch.object(saved_runs,"__file__",str(module)):
                self.assertEqual(saved_runs.default_capture_dir(),Path.cwd())
                captures=root/"captures";captures.mkdir()
                self.assertEqual(saved_runs.default_capture_dir(),captures)
            rec=Recording.create(Path(d)/"recovery",list(row(1,15,1800)))
            rec.step(row(1,15,1800));rec.step(row(2,80,3000))
            self.assertTrue(rec.export_name().endswith("_83kg_4point"))
            folder=rec.export_test_copy(captures)
            self.assertEqual(folder.name,rec.export_name())
            self.assertEqual((folder/"pressure_steps.csv").read_bytes(),rec.steps_path.read_bytes())
            self.assertEqual(rec.export_test_copy(captures).name,folder.name+"_1")


@unittest.skipIf(QApplication is None,"PyQt5 not installed")
class SavedRunGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_review_apply_and_cancel_no_sensors_or_output(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            path=write(root/"pressure_steps.csv",[
                row(1,15,1800),row(2,80,3000),
                row(1,18,1900,run="2",load=90),row(2,85,3200,run="2",load=90)])
            with patch("tools.platform_measurement_tester.festo_link.socket.socket",
                       side_effect=AssertionError("review tried to create socket")):
                w=Tester(root/"cfg.json",live=True);w.timer.stop()
                p=w.pressure
                try:
                    p.payload.setValue(12)
                    w.tabs.setCurrentIndex(3)
                    with patch("tools.platform_measurement_tester.saved_runs_ui.default_capture_dir",return_value=root):
                        w.saved_runs_btn.click()
                    dlg=p.run_browser
                    # Direct-open may work from outside the capture directory.
                    with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path),"")):
                        p.load_calibration_btn.click()
                    self.assertEqual(dlg.files.rowCount(),2)
                    self.assertEqual(dlg.points.rowCount(),4)
                    self.assertEqual(dlg.selected().payload,90)
                    self.assertEqual(p.payload.value(),12)
                    self.assertIsNone(p.loaded_path)
                    # Select older run; cancellation leaves both configuration and active data intact.
                    dlg.files.setCurrentCell(1,0)
                    self.assertEqual(dlg.selected().payload,83)
                    with patch.object(QMessageBox,"question",return_value=QMessageBox.No):
                        dlg.use_btn.click()
                    self.assertIsNone(p.loaded_path)
                    self.assertEqual(p.payload.value(),12)
                    with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
                        dlg.use_btn.click()
                    self.assertEqual(p.payload.value(),83)
                    self.assertEqual(p.loaded_calibration["run"],"1")
                    self.assertIn("83 kg",p.calibration_label.text())
                    self.assertFalse(p.armed)
                    self.assertIsNone(p.link)
                    self.assertEqual(p.sent,(0,)*6)
                    self.assertFalse(p.distance_btn.isEnabled())
                    self.assertEqual(p.loaded_path,path)
                    # Another preview must not overwrite the explicitly selected run.
                    dlg.files.setCurrentCell(0,0)
                    self.assertEqual(p.loaded_calibration["run"],"1")
                    # Physical seeds may be used in a twin, with no physical output.
                    twin=Tester(root/"twin.json",twin=True);twin.timer.stop()
                    try:
                        tp=twin.pressure
                        browser=tp._browser();browser.open_file(path)
                        self.assertEqual(browser.selected().qualified,2)
                        self.assertTrue(browser.use_btn.isEnabled())
                        self.assertIn("Physical capture",browser.eligibility.text())
                        with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
                            browser.use_btn.click()
                            self.assertEqual(tp.loaded_calibration["measurement_source"],"physical")
                            self.assertIn("Physical capture in simulation",tp.calibration_label.text())
                            self.assertEqual(tp.payload.value(),90)
                            self.assertFalse(tp.armed)
                            tp._arm()
                            self.assertTrue(tp.armed,tp.status.text())
                            self.assertTrue(tp.distance_btn.isEnabled())
                            self.assertEqual(tp.sent,(0,)*6)
                            self.assertEqual(tp.controller.goal,(0,)*6)
                            self.assertEqual(twin._row(__import__("time").monotonic())["measurement_source"],"simulated")
                            tp._disarm()
                        # Simulator output must remain barred from the live UI.
                        synthetic=write(root/"synthetic.csv",[
                            dict(row(1,15,1800),measurement_source="simulated",output_mode="twin_offline"),
                            dict(row(2,80,3000),measurement_source="simulated",output_mode="twin_offline")])
                        dlg.open_file(synthetic)
                        self.assertFalse(dlg.use_btn.isEnabled())
                        self.assertIn("cannot drive the live platform",dlg.eligibility.text())
                        self.assertEqual(p.loaded_calibration["measurement_source"],"physical")
                        browser.open_file(synthetic)
                        self.assertTrue(browser.use_btn.isEnabled())
                    finally:twin.close()
                finally:w.close()

    def test_export_picker_uses_captures_root(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);folder=root/"captures";folder.mkdir()
            w=Tester(root/"cfg.json");w.timer.stop()
            try:
                rec=w._create_session()
                rec.step({k:row(1,15,1800).get(k,"") for k in FIELDS})
                with patch("tools.platform_measurement_tester.app.default_capture_dir",return_value=folder), \
                     patch.object(QFileDialog,"getSaveFileName",return_value=("","")) as chooser:
                    w._export("steps")
                    self.assertEqual(Path(chooser.call_args.args[2]).parent,folder)
                    self.assertIn("83kg_4point_steps.csv",chooser.call_args.args[2])
                with patch("tools.platform_measurement_tester.pressure_ui.default_capture_dir",return_value=folder), \
                     patch.object(QFileDialog,"getExistingDirectory",return_value="") as chooser:
                    w.pressure._save_test()
                    self.assertEqual(Path(chooser.call_args.args[2]),folder)
            finally:w.close()
