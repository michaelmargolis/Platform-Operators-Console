"""Synthetic device/history smoke test, optional when PyQt5 is installed."""
import csv
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from tools.platform_measurement_tester.app import Tester
except ImportError:
    QApplication=None
from tools.platform_measurement_tester.protocols import EncoderFrame


@unittest.skipIf(QApplication is None,"PyQt5 not installed")
class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_reference_capture_check_stale_and_settings(self):
        with tempfile.TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            w=Tester(config); w.timer.stop()
            try:
                for p,vals in {"FL":(500,500,0),"FR":(500,-500,0),"RC":(-500,0,0)}.items():
                    for box,val in zip(w.coord[p],vals): box.setText(str(val))
                self.assertTrue(w._apply_geometry())

                def feed(pos,roll=0,pitch=0):
                    w.eh.clear();w.ah.clear()
                    now=time.monotonic()
                    for i in range(45):
                        t=now-2.2+i*.05
                        w.eh.add(t,EncoderFrame((pos,0.,0.,0.,0.,0.),i*50))
                        w.ah.add(t,(roll,pitch,0.))

                feed(10);w._zero(True,True)
                self.assertEqual(w.ezero,10)
                feed(40)
                w.case.setText("test-01");w.role.setCurrentIndex(1);w._capture()
                self.assertIn("test-01",w.baselines)
                w.ref.setCurrentText("FR")
                self.assertIsNone(w.ezero)
                feed(20);w._zero(True,False);feed(51.5)
                w.role.setCurrentIndex(2)
                with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
                    w._capture()
                self.assertEqual(w.table.rowCount(),2)
                with w.current.snapshot_path.open(newline="") as stream:
                    records=list(csv.DictReader(stream))
                self.assertEqual([r["kind"] for r in records],["reference","check"])
                self.assertAlmostEqual(float(records[1]["validation_error_mm"]),1.5)
                self.assertEqual(records[1]["assessment"],"Acceptable <=2 mm")
                self.assertEqual(w._row(time.monotonic()+3)["height_FL_mm"],"")
                w._save_config()
            finally:
                w.close()
            w2=Tester(config)
            try:
                self.assertEqual(w2.ref.currentText(),"FR")
                self.assertIsNotNone(w2.points)
                self.assertIsNone(w2.ezero)
            finally:
                w2.close()

    def test_inversion_fixed_width_recording_and_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            w=Tester(config); w.timer.stop()
            def feed(pos,roll=0,pitch=0):
                w.eh.clear(); w.ah.clear()
                now=time.monotonic()
                for i in range(45):
                    t=now-2.2+i*.05
                    w.eh.add(t,EncoderFrame((pos,0.,0.,0.,0.,0.),i*50))
                    w.ah.add(t,(roll,pitch,0.))
            try:
                feed(100); w._zero(True,True)
                w.invert.setChecked(True)
                self.assertIsNone(w.ezero)
                feed(100); w._tick()
                self.assertEqual(w.eheight.text(),"-100.00")
                w._zero(True,False); feed(80); w._tick()
                self.assertEqual(w.eheight.text(),"+20.00")
                self.assertEqual(w.eraw.text(),"+80.00")
                width=w.eheight.width()
                feed(-10); w._tick()
                self.assertEqual(w.eheight.text(),"+110.00")
                self.assertEqual(w.eheight.width(),width)
                w._log_toggle()
                self.assertIsNotNone(w.recording)
                self.assertFalse(w.invert.isEnabled())
                self.assertFalse(w.zero_both.isEnabled())
                w.last_plot=0; w._tick()
                n=len(w.hplot.samples)
                w.freeze.setChecked(True)
                feed(-11); w.last_plot=0; w._tick()
                self.assertEqual(len(w.hplot.samples),n)
                self.assertEqual(w.eheight.text(),"+111.00")
                self.assertEqual(w.recording.samples,2)
                w._capture()
                self.assertEqual(w.recording.snapshots,1)
                w._log_toggle()
                rec=w.current
                self.assertIsNone(w.recording)
                self.assertTrue(w.invert.isEnabled())
                self.assertTrue(w.save_full.isEnabled())
                out=Path(d)/"export.csv"
                rec.export("full",out)
                self.assertEqual(out.read_bytes(),rec.stream_path.read_bytes())
                with out.open(newline="") as f: rows=list(csv.DictReader(f))
                self.assertEqual(len(rows),2)
                self.assertEqual(float(rows[-1]["encoder_raw_mm"]),-11)
                self.assertEqual(float(rows[-1]["encoder_height_mm"]),111)
                self.assertEqual(rows[-1]["encoder_sign"],"-1")
                w._save_config()
            finally:
                w.close()
            w2=Tester(config); w2.timer.stop()
            try:
                self.assertTrue(w2.invert.isChecked())
                self.assertIsNone(w2.ezero)
                self.assertEqual(len(w2.sessions),1)
                self.assertEqual(w2.sessions[0].samples,2)
                self.assertEqual(w2.sessions[0].snapshots,1)
            finally:w2.close()

    def test_stale_and_disconnect_recording(self):
        with tempfile.TemporaryDirectory() as d:
            w=Tester(Path(d)/"config.json"); w.timer.stop()
            try:
                w.eh.add(time.monotonic(),EncoderFrame((20,0,0,0,0,0),50))
                w._log_toggle(); w._tick()
                rec=w.recording
                self.assertEqual(rec.samples,1)
                with self.assertRaises(ValueError):
                    rec.export("full",Path(d)/"live.csv")
                w.eh.clear(); w.last_plot=0; w._tick()
                self.assertEqual(w.eheight.text(),"—")
                self.assertEqual(rec.samples,2)
                self.assertIsNone(w.hplot.samples[-1][1][0])
                w._tick()
                self.assertEqual(rec.samples,2)
                w._disconnect("encoder","synthetic disconnect")
                self.assertIsNone(w.recording)
                self.assertTrue(w.save_full.isEnabled())
                with rec.stream_path.open(newline="") as f: rows=list(csv.DictReader(f))
                self.assertEqual(rows[-1]["encoder_raw_mm"],"")
            finally:w.close()

    def test_old_sign_setting(self):
        with tempfile.TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            config.write_text('{"sign":"-1"}')
            w=Tester(config);w.timer.stop()
            try:self.assertTrue(w.invert.isChecked())
            finally:w.close()


if __name__=="__main__":
    unittest.main()
