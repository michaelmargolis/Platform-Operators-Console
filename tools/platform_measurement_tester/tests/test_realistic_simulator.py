"""Regression checks for the offline model and GUI wiring, never live I/O."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.platform_measurement_tester.realistic_simulator import RealisticPlant, load_model
from tools.platform_measurement_tester.pressure import Settings
from tools.platform_measurement_tester.simulator_runner import run_case
from tools.platform_measurement_tester.festo_link import OfflineTwinLink

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PyQt5.QtWidgets import QApplication
    from tools.platform_measurement_tester.app import Tester
except ImportError:
    QApplication=None


class RealisticCoreTests(unittest.TestCase):
    def test_contact_loss_and_reacquisition(self):
        p=RealisticPlant()
        zero=p.advance((0,)*6,0)
        self.assertEqual(zero.height,0)
        up=p.advance((6000,)*6,120)
        self.assertFalse(up.contact)
        self.assertGreater(up.actual_height,up.height)
        self.assertEqual(up.height,p.model["encoder_limit_mm"])
        self.assertEqual(p.advance((6000,)*6,140).height,up.height)
        down=p.advance((2500,)*6,240)
        self.assertTrue(down.contact)
        self.assertLess(down.height,up.height)
        self.assertLess(p.advance((0,)*6,300).height,1)

    def test_measured_load_model_and_fixture(self):
        m=load_model()
        self.assertEqual(len(m["training_sessions"]),2)
        self.assertEqual(m["loaded_response"]["payload_kg"],83)
        self.assertEqual(m["loaded_fixture"]["payload"],83)
        a,b,c=RealisticPlant(payload=0),RealisticPlant(payload=41.5),RealisticPlant(payload=83)
        for plant in (a,b,c):plant.advance((0,)*6,0)
        vals=[plant.advance((3000,)*6,120).height for plant in (a,b,c)]
        self.assertGreater(vals[0],vals[-1])
        self.assertTrue(vals[-1]<vals[1]<vals[0],vals)
        d=RealisticPlant(payload=120)
        d.advance((0,)*6,0)
        self.assertEqual(d.advance((3000,)*6,120).height,vals[-1])
        # 83 kg approached the pressure ceiling below the encoder limit.
        c.advance((6000,)*6,240)
        self.assertTrue(c.last_observation.contact)
        self.assertLess(c.last_observation.height,m["encoder_limit_mm"])

    def test_lag_memory_and_repeatability(self):
        for scenario in ("nominal","noise"):
            a,b=RealisticPlant(scenario),RealisticPlant(scenario)
            for i in range(150):
                w=(1500,)*6 if i<90 else (1200,)*6
                self.assertEqual(a.advance(w,i*.05),b.advance(w,i*.05))
            self.assertNotEqual(a.last_observation.height,RealisticPlant(scenario).advance((1200,)*6,0).height)
        p=RealisticPlant();p.advance((0,)*6,0)
        instant=p.advance((2500,)*6,.05)
        settled=p.advance((2500,)*6,60)
        self.assertLess(instant.height,settled.height)
        with self.assertRaises(ValueError):p.advance((2500,)*6,59)

    def test_model_metadata_and_regression_faults(self):
        m=load_model()
        self.assertNotEqual(m["training"]["sha256"],m["holdout"]["sha256"])
        with patch("socket.socket",side_effect=AssertionError("Simulator tried network I/O")):
            for name in ("encoder-drop","imu-drop","inverted","abort"):
                with self.subTest(case=name):
                    result,rows=run_case(name,m,Settings(),limit_s=60)
                    self.assertTrue(result["pass"],result)
                    self.assertTrue(result["no_change_after_fault_or_hold"])
                    if name!="abort":self.assertTrue(any(r["kind"]=="fault" for r in rows))

    def test_nominal_range(self):
        result,_=run_case("range",load_model(),Settings(),limit_s=300)
        self.assertTrue(result["pass"],result)
        self.assertTrue(result["parked"])


@unittest.skipIf(QApplication is None,"PyQt5 not installed")
class RealisticGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_offline_mode_isolated_settings_and_frames(self):
        with tempfile.TemporaryDirectory() as d, patch("socket.socket",side_effect=AssertionError("Unexpected socket")):
            path=Path(d)/"realistic.json"
            w=Tester(path,twin=True,realistic="nominal")
            w.timer.stop()
            try:
                self.assertIs(w.link_factory,OfflineTwinLink)
                self.assertEqual(w.window.value(),2)
                self.assertEqual(w.pressure.inputs["slew"].value(),300)
                self.assertEqual(w._settings()["settings_mode"],"realistic_twin")
                self.assertIn("NO NETWORK OUTPUT",w.twin_banner.text())
                row=w._row(w.realistic_plant.last)
                self.assertEqual(row["measurement_source"],"simulated")
                self.assertEqual(row["output_mode"],"realistic_simulator:nominal")
                self.assertEqual(row["encoder_height_mm"],0)
                w._save_config()
            finally:w.close()
            live=Tester(path,live=True);live.timer.stop()
            try:
                self.assertIsNone(live.ezero)
                self.assertIn("Twin settings cannot be loaded",live.msg.text())
            finally:live.close()

    def test_incompatible_modes_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"unused.json"
            for kwargs in (dict(live=True),dict(twin=True,twin_ip="127.0.0.1"),{}):
                with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                    Tester(path,realistic="nominal",**kwargs)

    def test_realistic_gui_arms_records_and_holds_on_missing_sensor(self):
        from PyQt5.QtWidgets import QMessageBox
        now=[1000.]
        with tempfile.TemporaryDirectory() as d, \
             patch("time.monotonic",side_effect=lambda:now[0]), \
             patch.object(QMessageBox,"question",return_value=QMessageBox.Yes), \
             patch.object(QMessageBox,"warning",return_value=QMessageBox.Yes), \
             patch("socket.socket",side_effect=AssertionError("Unexpected network output")), \
             patch("tools.platform_measurement_tester.app.SerialInput",side_effect=AssertionError("Unexpected serial")):
            w=Tester(Path(d)/"realistic.json",twin=True,realistic="encoder-drop")
            w.timer.stop()
            p=w.pressure
            try:
                p._arm()
                self.assertTrue(p.armed)
                self.assertTrue(w.recording)
                p._start("range")
                for _ in range(400):
                    now[0]+=.051
                    w._tick()
                    if p.controller.state=="fault":break
                self.assertEqual(p.controller.state,"fault")
                self.assertIn("Sensor data stale/missing",p.controller.status)
                self.assertIsNone(p.last_actual)
                sent=p.sent
                for _ in range(20):
                    now[0]+=.051
                    w._tick()
                self.assertEqual(p.sent,sent)
                self.assertGreater(w.recording.samples,0)
                self.assertTrue(p.save_test_btn.isEnabled())
            finally:w.close()
