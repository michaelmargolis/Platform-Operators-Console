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

    def test_pressure_parameter_groups_preserve_configuration(self):
        from dataclasses import fields
        from tools.platform_measurement_tester.pressure import Settings
        with tempfile.TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            w=Tester(config,live=True);w.timer.stop()
            try:
                p=w.pressure
                self.assertIn("QTabBar::tab:selected",w.styleSheet())
                self.assertIn("font-weight: bold",w.styleSheet())
                self.assertEqual([p.config_tabs.tabText(i) for i in range(3)],
                                 ["General","Levelling","Sweeps"])
                self.assertEqual(set(p.inputs),{f.name for f in fields(Settings)}-{"payload","ratios"})
                for key,index,value in (("step",0,120),("target_roll",1,0.15),
                                        ("distance_low_step",2,4)):
                    self.assertTrue(p.config_tabs.widget(index).isAncestorOf(p.inputs[key]))
                    p.inputs[key].setValue(value)
                self.assertIn("120 mbar",p.config_summary.text())
                self.assertIn("4 mm (10–30)",p.distance_settings_label.text())
                expected=p.get_config()
                w._save_config()
            finally:w.close()
            w=Tester(config,live=True);w.timer.stop()
            try:self.assertEqual(w.pressure.get_config(),expected)
            finally:w.close()

    def test_tab_width_reserves_bold_font_at_larger_text_size(self):
        from PyQt5 import QtCore, QtGui
        from tools.platform_measurement_tester.pressure_ui import BoldTabBar
        with tempfile.TemporaryDirectory() as d:
            w=Tester(Path(d)/"config.json",live=True);w.timer.stop()
            try:
                w.resize(1100,950);w.show()
                w.tabs.setCurrentIndex(2)
                w.pressure.config_dialog.show()
                for tabs in (w.tabs,w.pressure.control_tabs,w.pressure.config_tabs):
                    bar=tabs.tabBar()
                    self.assertIsInstance(bar,BoldTabBar)
                    self.assertEqual(bar.elideMode(),QtCore.Qt.ElideNone)
                    self.assertTrue(bar.usesScrollButtons())
                    original=QtGui.QFont(bar.font())
                    for extra in (0,3):
                        font=QtGui.QFont(original)
                        font.setPointSizeF(original.pointSizeF()+extra)
                        bar.setFont(font)
                        for selected in range(tabs.count()):
                            tabs.setCurrentIndex(selected)
                            self.app.processEvents()
                            bold=QtGui.QFont(bar.font());bold.setBold(True)
                            metrics=QtGui.QFontMetrics(bold)
                            for i in range(tabs.count()):
                                width=metrics.size(QtCore.Qt.TextShowMnemonic,tabs.tabText(i)).width()
                                self.assertGreaterEqual(bar.tabRect(i).width(),width+28,
                                                        (tabs.tabText(i),selected,extra))
                    bar.setFont(original)
            finally:
                w.pressure.config_dialog.close()
                w.close()

    def test_startup_dialog_connect_retry_zero_and_continue(self):
        class Stream:
            def read(self):return b""
            def close(self):pass
        with tempfile.TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            config.write_text('{"transport":"Serial","encoder_port":"COM5","imu_port":"COM6","invert":true,"window_s":0.5}')
            w=Tester(config,live=True);w.timer.stop()
            try:
                w.show()
                dlg=w.open_startup_sensor_dialog()
                self.assertIsNotNone(dlg)
                self.assertTrue(dlg.isVisible())
                self.assertIsNone(w.enc)
                self.assertIsNone(w.imu)
                self.assertFalse(dlg.zero_btn.isEnabled())
                encoder,imu=Stream(),Stream()
                with patch("tools.platform_measurement_tester.app.SerialInput",
                           side_effect=[encoder,OSError("IMU unavailable"),imu]) as connect:
                    dlg.connect_btn.click()
                    self.assertIs(w.enc,encoder)
                    self.assertIsNone(w.imu)
                    self.assertIn("IMU unavailable",dlg.imu_status.text())
                    self.assertTrue(dlg.connect_btn.isEnabled())
                    dlg.connect_btn.click()
                    self.assertIs(w.enc,encoder)
                    self.assertIs(w.imu,imu)
                    self.assertEqual([c.args[0] for c in connect.call_args_list],["COM5","COM6","COM6"])
                self.assertFalse(dlg.connect_btn.isEnabled())
                # No fresh observations: cannot zero.
                dlg.zero_btn.click()
                self.assertIsNone(w.ezero)
                self.assertIsNone(w.azero)
                self.assertIn("fresh",dlg.message.text())
                # Stable synthetic samples, with deliberately nonzero raw readings.
                now=time.monotonic()
                for i in range(15):
                    t=now-.70+i*.05
                    w.eh.add(t,EncoderFrame((123,0,0,0,0,0),i*50))
                    w.ah.add(t,(6.,-11.,0.))
                w._tick()
                self.assertEqual(dlg.height.text(),"-123.00")
                self.assertIn("ready to zero",dlg.datum_status.text())
                dlg.zero_btn.click()
                self.assertEqual(w.ezero,123.)
                self.assertIsNotNone(w.azero)
                self.assertAlmostEqual(float(dlg.height.text()),0.)
                self.assertAlmostEqual(float(dlg.roll.text()),0.)
                self.assertAlmostEqual(float(dlg.pitch.text()),0.)
                self.assertIn("datums established",dlg.datum_status.text())
                # Offset remains applied to new readings, not just at the zero click.
                now=time.monotonic()
                w.eh.add(now,EncoderFrame((108,0,0,0,0,0),1000))
                w.ah.add(now,(6.1,-11.,0.))
                w._tick()
                self.assertEqual(dlg.height.text(),"+15.00")
                self.assertNotEqual(float(dlg.roll.text()),0.)
                # Restore a stable parked window before continuing.
                w.eh.clear();w.ah.clear()
                now=time.monotonic()
                for i in range(15):
                    t=now-.70+i*.05
                    w.eh.add(t,EncoderFrame((123,0,0,0,0,0),1000+i*50))
                    w.ah.add(t,(6.,-11.,0.))
                w._tick()
                dlg.continue_btn.click()
                self.assertFalse(dlg.isVisible())
                self.assertEqual(w.tabs.currentIndex(),2)
                self.assertFalse(w.pressure.armed)
                self.assertIsNone(w.recording)
            finally:w.close()

    def test_startup_dialog_only_for_saved_serial_pair(self):
        with tempfile.TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            cases=[({},False,False),
                   ({"encoder_port":"COM5"},False,False),
                   ({"encoder_port":"COM5","imu_port":"COM6","transport":"TCP"},False,False),
                   ({"encoder_port":"COM5","imu_port":"COM6"},True,False),
                   ({"encoder_port":"COM5","imu_port":"COM6"},False,True)]
            for settings,twin,expected in cases:
                with self.subTest(settings=settings,twin=twin):
                    import json
                    config.write_text(json.dumps(settings))
                    w=Tester(config,twin=twin);w.timer.stop()
                    try:
                        dlg=w.open_startup_sensor_dialog()
                        self.assertEqual(dlg is not None,expected)
                        if dlg:
                            dlg.continue_btn.click()
                            self.assertEqual(w.tabs.currentIndex(),0)
                    finally:w.close()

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

    @patch("time.monotonic", return_value=100.0)
    def test_inversion_fixed_width_recording_and_recovery(self, clock):
        # Force both readings to share a host timestamp, as can happen with
        # a coarse clock or a synthetic feed. This must not lose a sample.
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

    @patch("time.monotonic", return_value=100.0)
    def test_recording_distinguishes_frames_sharing_host_time(self, clock):
        with tempfile.TemporaryDirectory() as d:
            w=Tester(Path(d)/"config.json");w.timer.stop()
            try:
                enc=EncoderFrame((20,0,0,0,0,0),50)
                angles=(0.,0.,0.)
                w.eh.add(100.,enc)
                w.ah.add(100.,angles)
                w._log_toggle();w._tick()
                rec=w.recording
                self.assertEqual(rec.samples,1)
                w._tick()  # GUI refresh without new data
                self.assertEqual(rec.samples,1)
                w.eh.add(100.,enc)  # new observation even with identical content
                w._tick()
                self.assertEqual(rec.samples,2)
                w.ah.add(100.,angles)
                w._tick()
                self.assertEqual(rec.samples,3)
                w.eh.clear();w.eh.add(100.,enc)
                w._tick()
                self.assertEqual(rec.samples,4)  # history reset must not reuse identity
                clock.return_value=101.0
                w._tick()  # both observations now stale
                self.assertEqual(rec.samples,5)
                w._tick()
                self.assertEqual(rec.samples,5)
                w.eh.add(101.,enc);w.ah.add(101.,angles)
                w._tick()
                self.assertEqual(rec.samples,6)
                w._log_toggle()
                with rec.stream_path.open(newline="") as f:
                    rows=list(csv.DictReader(f))
                self.assertEqual(len(rows),6)
                self.assertTrue(all(float(r["encoder_host_s"])==100. for r in rows[:4]))
                self.assertEqual(rows[4]["encoder_host_s"],"")
                self.assertEqual(rows[4]["imu_host_s"],"")
                self.assertEqual(float(rows[5]["encoder_host_s"]),101.)
            finally:w.close()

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

    def test_live_arm_advisory_pressure_and_fault_record(self):
        class Link:
            def __init__(self,ip,root):
                self.sent=[];self.closed=False
            def poll(self,now):pass
            def actual(self,now):return None
            def send(self,words):self.sent.append(words)
            def close(self):self.closed=True
        with tempfile.TemporaryDirectory() as d:
            w=Tester(Path(d)/"config.json",live=True,link_factory=Link);w.timer.stop()
            try:
                w.invert.setChecked(True)
                now=time.monotonic()
                for i in range(45):
                    t=now-2.2+i*.05
                    w.eh.add(t,EncoderFrame((0,0,0,0,0,0),i*50))
                    w.ah.add(t,(0,0,0))
                w._zero(True,True)
                with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
                    w.pressure._arm()
                self.assertTrue(w.pressure.armed,w.msg.text())
                link=w.pressure.link
                self.assertEqual(link.sent,[])
                self.assertIsNotNone(w.recording)
                self.assertFalse(w.invert.isEnabled())
                for b in w.pressure.manual:b.setValue(100)
                w.pressure._manual();w._tick()
                self.assertTrue(link.sent)
                self.assertTrue(all(x>0 for x in link.sent[-1]))
                self.assertIn("unavailable",w.pressure.feedback.text())
                before=link.sent[-1]
                w.eh.clear();w.pressure.last_tx=0;w._tick()
                self.assertEqual(w.pressure.controller.state,"fault")
                self.assertEqual(link.sent[-1],before)
                rec=w.recording
                self.assertEqual(rec.steps,1)
                rows=rec.read_steps()
                self.assertEqual(rows[0]["kind"],"fault")
                self.assertEqual(rows[0]["command_mbar_5"],str(before[5]))
                self.assertEqual(rows[0]["read_mbar_5"],"")
                with patch.object(QMessageBox,"warning",return_value=QMessageBox.Yes):
                    self.assertTrue(w.pressure._disarm())
                self.assertTrue(link.closed)
                self.assertTrue(w.save_steps.isEnabled())
                rec.export("steps",Path(d)/"steps.csv")
                self.assertEqual(rec.steps_path.read_bytes(),(Path(d)/"steps.csv").read_bytes())
            finally:
                with patch.object(QMessageBox,"warning",return_value=QMessageBox.Yes):w.close()

    def test_manual_level_csv_offset_and_difference(self):
        from tools.platform_measurement_tester.pressure import Controller, Settings, Sample
        class Link:
            def __init__(self,ip,root):pass
            def poll(self,now):pass
            def actual(self,now):return None
            def send(self,words):pass
            def close(self):pass
        with tempfile.TemporaryDirectory() as d:
            w=Tester(Path(d)/"config.json",live=True,link_factory=Link);w.timer.stop()
            def feed(pos):
                w.eh.clear();w.ah.clear()
                now=time.monotonic()
                for i in range(45):
                    t=now-2.2+i*.05
                    w.eh.add(t,EncoderFrame((pos,0,0,0,0,0),i*50))
                    w.ah.add(t,(0,0,0))
            try:
                feed(0);w._zero(True,True)
                with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):w.pressure._arm()
                self.assertTrue(w.pressure.armed)
                c=w.pressure.controller
                c.mode="level";c.level_index=3;c.targets=[20,80,140,190];c.end_height=205;c.contact_ceiling=200
                c.action="trim";c.base=(3000,)*6;c.goal=(3050,2990,2980,3020,3010,3000)
                c.sent=c.goal;w.pressure.sent=c.goal;c.transmit=True
                c.before=Sample(189,.4,.6,True);c.level_start=time.monotonic()-12
                feed(-190)
                c._level_done(time.monotonic(),Sample(190,0,0,True),"preferred")
                w.pressure.manual_top["FL"].setText("196")
                w.pressure.manual_top["FR"].setText("197")
                w.pressure.manual_top["RC"].setText("195.5")
                w.pressure._record(False)
                r=w.recording.read_steps()[-1]
                self.assertEqual(r["kind"],"level")
                self.assertEqual(float(r["manual_FL_contact_mm"]),190)
                self.assertEqual(float(r["manual_FR_lift_mm"]),191)
                self.assertEqual(float(r["manual_FR_minus_FL_mm"]),1)
                self.assertEqual(float(r["manual_RC_minus_FL_mm"]),-.5)
                self.assertEqual(r["manual_FL_reference_source"],"manual FL")
                self.assertEqual(r["command_mbar_5"],r["initial_mbar_5"])
            finally:
                with patch.object(QMessageBox,"warning",return_value=QMessageBox.Yes):w.close()

    def test_old_sign_setting(self):
        with tempfile.TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            config.write_text('{"sign":"-1"}')
            w=Tester(config);w.timer.stop()
            try:self.assertTrue(w.invert.isChecked())
            finally:w.close()


if __name__=="__main__":
    unittest.main()
