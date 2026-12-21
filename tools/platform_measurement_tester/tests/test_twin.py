"""Exercise a complete simulated commissioning workflow without physical I/O."""
import csv
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.platform_measurement_tester.festo_link import (
    OfflineTwinLink, TwinFestoLink, validate_twin_ip)
from tools.platform_measurement_tester.simulated_sensors import frames, simulated_pose

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PyQt5.QtWidgets import QApplication, QMessageBox, QFileDialog, QDialogButtonBox, QLineEdit
    from PyQt5.QtCore import QTimer
    from tools.platform_measurement_tester.app import Tester
except ImportError:
    QApplication = None


class TwinCoreTests(unittest.TestCase):
    def test_endpoint_restriction_and_offline_transport(self):
        for ip in ["192.168.0.10", "192.168.0.50", "192.168.1.255",
                   "192.168.1.0", "255.255.255.255", "localhost", "8.8.8.8"]:
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                validate_twin_ip(ip)
        self.assertEqual(validate_twin_ip("192.168.1.50"), "192.168.1.50")
        self.assertEqual(validate_twin_ip("127.0.0.1"), "127.0.0.1")
        with patch("tools.platform_measurement_tester.festo_link.socket.socket",
                   side_effect=AssertionError("offline tried to open socket")):
            link=OfflineTwinLink("offline", ".")
            link.send((100,)*6)
            self.assertEqual(link.words,(100,)*6)
            self.assertIsNone(link.actual(0))
            link.close()
            with self.assertRaises(ValueError):TwinFestoLink("192.168.0.10", ".")

    def test_explicit_twin_endpoint_uses_existing_transport(self):
        with patch.object(TwinFestoLink,"_open") as op:
            TwinFestoLink("192.168.1.50", ".")
            op.assert_called_once_with("192.168.1.50")

    def test_sensor_sign_plateau_and_tilt(self):
        self.assertEqual(simulated_pose((0,)*6),(0,0,0))
        enc,angles,_,_=frames((2000,)*6,10,2)
        self.assertEqual(enc.positions[2],-48)
        self.assertGreater(angles[0],0)
        self.assertGreater(angles[1],0)
        self.assertEqual(simulated_pose((5000,)*6)[0],205)
        self.assertEqual(simulated_pose((6000,)*6)[0],205)


@unittest.skipIf(QApplication is None,"PyQt5 not installed")
class TwinGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_physical_mode_rejects_saved_twin_settings(self):
        with tempfile.TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            config.write_text(json.dumps({"settings_mode":"twin","pressure":{"slew":6000},"window_s":.5}))
            w=Tester(config,live=True);w.timer.stop()
            try:
                self.assertEqual(w.pressure.inputs["slew"].value(),300)
                self.assertEqual(w.pressure.inputs["discovery_slew"].value(),100)
                self.assertEqual(w.window.value(),2)
                self.assertIsNone(w.ezero)
                self.assertIn("Twin settings cannot be loaded",w.msg.text())
            finally:w.close()

    def test_abort_fourth_height_save_three_records_while_armed(self):
        now=[1000.]
        with tempfile.TemporaryDirectory() as d, \
             patch("time.monotonic",side_effect=lambda:now[0]), \
             patch.object(QMessageBox,"question",return_value=QMessageBox.Yes), \
             patch.object(QMessageBox,"warning",return_value=QMessageBox.Yes), \
             patch.object(QMessageBox,"information") as saved, \
             patch.object(QFileDialog,"getExistingDirectory",return_value=d):
            w=Tester(Path(d)/"twin.json",twin=True);w.timer.stop()
            p=w.pressure
            def tick():
                now[0]+=.051
                w._tick()
            try:
                p._arm()
                p._start("level")
                self.assertFalse(p.save_test_btn.isEnabled())
                levels=0
                for _ in range(15000):
                    tick()
                    state=p.controller.state
                    self.assertNotEqual(state,"fault",p.controller.status)
                    if state=="manual_measure":
                        self.assertTrue(p.save_test_btn.isEnabled())
                        p._fill_simulated();p._record(False);levels+=1
                    elif state=="next_level":
                        p._continue()
                        if levels==3:
                            self.assertFalse(p.save_test_btn.isEnabled())
                            p._hold()
                            break
                else:self.fail("Three points not completed")
                self.assertEqual(p.controller.state,"held")
                self.assertTrue(p.armed)
                self.assertTrue(p.save_test_btn.isEnabled())
                rec=w.recording
                goal=p.controller.goal
                p._save_test()
                folder=Path(d)/rec.export_name()
                self.assertTrue(saved.called)
                self.assertEqual((folder/"full.csv").read_bytes(),rec.stream_path.read_bytes())
                self.assertEqual((folder/"pressure_steps.csv").read_bytes(),rec.steps_path.read_bytes())
                with (folder/"pressure_steps.csv").open(newline="") as f:
                    rows=list(csv.DictReader(f))
                self.assertEqual(sum(row["kind"]=="level" for row in rows),3)
                self.assertTrue(any(row["kind"]=="hold" for row in rows))
                self.assertIs(w.recording,rec)
                self.assertEqual(p.controller.goal,goal)
                self.assertEqual(p.controller.state,"held")
                p._save_test()
                self.assertTrue((Path(d)/(rec.export_name()+"_1")/"pressure_steps.csv").is_file())
                # Failed fourth point must also expose Save without disarm.
                p.controller.hold("Synthetic test fault",True);p._refresh()
                self.assertTrue(p.save_test_btn.isEnabled())
                p._floor()
                for _ in range(3000):
                    tick()
                    if p.controller.state=="idle":break
                else:self.fail(p.controller.status)
                p._disarm()
                self.assertFalse(p.armed)
                self.assertEqual(w.tabs.tabText(w.tabs.currentIndex()),"Review && Save")
                self.assertTrue(w.save_steps.isEnabled())
                # Import a real saved partial event CSV while disarmed.
                path=folder/"pressure_steps.csv"
                from tools.platform_measurement_tester.distance import read_calibration
                from tools.platform_measurement_tester.pressure import interpolate_pressure
                with self.assertRaisesRegex(ValueError,"physical vs twin"):
                    read_calibration(path,p.settings(),simulated=False,points=w.points,
                                     axis_map=w.map_text,channel=w.ch.value(),lookup=interpolate_pressure)
                w.tabs.setCurrentIndex(2)
                p.control_tabs.setCurrentIndex(2)
                p.payload.setValue(20)
                with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path),"")):
                    p.load_calibration_btn.click()
                    self.assertIsNone(p.loaded_path)
                    self.assertEqual(p.run_browser.selected().payload,0)
                    self.assertEqual(p.run_browser.selected().qualified,3)
                    self.assertEqual(p.payload.value(),20)
                    self.assertIn("Review only",w.msg.text())
                    p.run_browser.hide()
                # Exercise the actual button and non-native file dialog, not
                # just a mocked picker or the private slot.
                seen=[]
                def choose_csv():
                    dlg=QApplication.activeModalWidget()
                    if isinstance(dlg,QFileDialog):
                        seen.append(dlg.testOption(QFileDialog.DontUseNativeDialog))
                        edit=dlg.findChild(QLineEdit,"fileNameEdit")
                        if edit:
                            edit.setText(str(path))
                            edit.textEdited.emit(str(path))
                        buttons=dlg.findChild(QDialogButtonBox)
                        if buttons:
                            btn=buttons.button(QDialogButtonBox.Open)
                            if btn:btn.click()
                        if dlg.isVisible():dlg.close()
                    elif dlg is not None:
                        dlg.close()
                QTimer.singleShot(100,choose_csv)
                p.load_calibration_btn.click()
                self.assertEqual(seen,[True],"Click did not open the Qt file picker")
                self.assertIsNone(p.loaded_path,w.msg.text())
                self.assertEqual(p.run_browser.selected().qualified,3)
                p.run_browser.use_btn.click()
                self.assertIsNotNone(p.loaded_path,w.msg.text())
                self.assertEqual(p.payload.value(),0)
                self.assertEqual(len(p.loaded_calibration["anchors"]),3)
                self.assertIn("#16803c",p.calibration_label.styleSheet())
                self.assertFalse(p.armed)
                with patch.object(QFileDialog,"getOpenFileName",side_effect=RuntimeError("test dialog failure")):
                    p.load_calibration_btn.click()
                self.assertIn("test dialog failure",w.msg.text())
                self.assertIsNotNone(p.loaded_path)
                with patch.object(QFileDialog,"getOpenFileName",return_value=("","")):
                    p.load_calibration_btn.click()
                self.assertIn("cancelled",w.msg.text())
                self.assertIsNotNone(p.loaded_path)
                self.assertEqual(p.sent,(0,)*6)
                p._arm()
                self.assertTrue(p.armed,p.status.text())
                self.assertTrue(p.distance_btn.isEnabled(),p.calibration_label.text())
                self.assertEqual(p.sent,(0,)*6)
                self.assertEqual(p.controller.goal,(0,)*6)
                self.assertEqual(len(p.controller.calibration),3)
                # Also allow importing after arming, without moving.
                with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path),"")):
                    p.load_calibration_btn.click()
                    p.run_browser.use_btn.click()
                highest=p.controller.calibration[-1][0]
                p._start("distance")
                for _ in range(15000):
                    tick()
                    self.assertNotEqual(p.controller.state,"fault",p.controller.status)
                    if p.controller.state=="done":break
                else:self.fail(p.controller.status)
                self.assertEqual(p.controller.distance_failures,0)
                distance_rows=[r for r in w.recording.read_steps() if r["kind"]=="distance_step"]
                self.assertTrue(distance_rows)
                self.assertTrue(all(r["calibration_source"].endswith("pressure_steps.csv (run 1)") for r in distance_rows))
                self.assertLessEqual(max(float(r["pressure_target_height_mm"]) for r in distance_rows),highest)
                self.assertEqual(p.sent,(0,)*6)
                p._disarm()
            finally:w.close()

    def test_full_offline_workflow(self):
        now=[1000.]
        with tempfile.TemporaryDirectory() as d, \
             patch("time.monotonic",side_effect=lambda:now[0]), \
             patch.object(QMessageBox,"question",return_value=QMessageBox.Yes), \
             patch.object(QMessageBox,"warning",return_value=QMessageBox.Yes), \
             patch("tools.platform_measurement_tester.festo_link.socket.socket",
                   side_effect=AssertionError("offline opened network socket")), \
             patch("tools.platform_measurement_tester.app.SerialInput",
                   side_effect=AssertionError("offline opened serial port")), \
             patch("tools.platform_measurement_tester.app.TcpInput",
                   side_effect=AssertionError("offline opened TCP sensor")):
            w=Tester(Path(d)/"twin.json",twin=True);w.timer.stop()
            p=w.pressure
            def tick():
                now[0]+=.051
                w._tick()
            def until(predicate,limit=15000):
                for _ in range(limit):
                    tick()
                    if predicate():return
                    if p.controller and p.controller.state=="fault":
                        self.fail(p.controller.status)
                self.fail("Timed out: "+p.controller.status)
            try:
                self.assertFalse(w.ebtn.isEnabled())
                self.assertFalse(p.ip.isEnabled())
                self.assertEqual(p.ip.text(),"offline")
                self.assertTrue(w._row(now[0],True)["stable"])
                self.assertEqual(w._row(now[0])["encoder_height_mm"],0)
                p._arm()
                self.assertTrue(p.armed,p.status.text())

                # All controls that can stop or save a run remain outside the
                # test-specific pages, and remain available on every page.
                self.assertEqual([p.control_tabs.tabText(i) for i in range(p.control_tabs.count())],
                                 ["Pressure","4-point calibration","Distance sweep","D-to-P validation"])
                for button in (p.arm_btn,p.disarm_btn,p.save_test_btn,p.hold_btn,p.floor_btn):
                    self.assertFalse(p.control_tabs.isAncestorOf(button))
                w.tabs.setCurrentIndex(2)
                p.control_tabs.setCurrentIndex(0)
                controller=p.controller
                def switch_page(index):
                    snapshot=(controller.state,controller.goal,p.sent,controller.run_id)
                    p.control_tabs.setCurrentIndex(index)
                    self.app.processEvents()
                    self.assertIs(p.controller,controller)
                    self.assertEqual((controller.state,controller.goal,p.sent,controller.run_id),snapshot)

                # Manual command, sit at height, return to zero.
                for box in p.manual:box.setValue(2000)
                p.manual_btn.click()
                switch_page(2)
                until(lambda:p.controller.state=="held")
                self.assertAlmostEqual(w._row(now[0])["encoder_height_mm"],48.)
                p._floor()
                until(lambda:p.controller.state=="idle" and p.sent==(0,)*6)

                # Up/down pressure sweep, including contact guard.
                switch_page(0)
                p.sweep_btn.click()
                self.assertEqual(p.controller.mode,"sweep")
                switch_page(1)
                until(lambda:p.controller.state=="done")
                self.assertEqual(p.sent,(0,)*6)

                # Discovery, verified parked return, then ascending four-point measurements.
                p.level_btn.click()
                self.assertIn("#c45a00",p.level_progress.styleSheet())
                switch_page(2)
                levels=0
                for _ in range(15000):
                    tick()
                    st=p.controller.state
                    if st=="fault":self.fail(p.controller.status)
                    self.assertNotEqual(st,"reseat")
                    if st=="next_level":
                        self.assertIn("#16803c",p.level_progress.styleSheet())
                        if levels==1:self.assertIn("next height",p.confirm_btn.text())
                        p._continue()
                        self.assertIn("#c45a00",p.level_progress.styleSheet())
                    elif st=="manual_measure":
                        self.assertIn("#16803c",p.level_progress.styleSheet())
                        # Exercise alternate result colours without changing the
                        # synthetic test's actual recorded result.
                        result=p.controller.pending_level["result"]
                        p.controller.pending_level["result"]="unsuccessful"
                        p._refresh()
                        self.assertIn("#b91c1c",p.level_progress.styleSheet())
                        p.controller.pending_level["result"]="acceptable"
                        p._refresh()
                        self.assertIn("#16803c",p.level_progress.styleSheet())
                        p.controller.pending_level["result"]=result
                        p._refresh()
                        if levels==0:
                            self.assertIsNotNone(p.controller.end_height)
                            self.assertIn("Level 1/4",p.level_progress.text())
                        switch_page(1)
                        self.assertIn("awaiting record",p.level_cells[levels][2].text())
                        p._fill_simulated()
                        self.assertTrue(all(box.text() for box in p.manual_top.values()))
                        p.record_btn.click()
                        self.assertIn("recorded",p.level_cells[levels][2].text())
                        levels+=1
                    elif st=="held":break
                else:self.fail(p.controller.status)
                self.assertEqual(levels,4)
                self.assertIn("#16803c",p.level_progress.styleSheet())
                # Review and individual exports at the completed fourth point
                # must not change the controller, output, or active recording.
                rec=w.recording
                stream=rec.stream
                before=(controller.state,controller.goal,p.sent,controller.run_id)
                self.assertTrue(w.tabs.isTabEnabled(3))
                w.tabs.setCurrentIndex(3)
                self.assertEqual(w.tabs.currentIndex(),3)
                self.assertEqual(w.table.rowCount(),rec.steps+rec.snapshots)
                self.assertTrue(w.save_steps.isEnabled())
                self.assertTrue(w.save_full.isEnabled())
                self.assertFalse(w.new_capture.isEnabled())
                self.assertFalse(w.load_btn.isEnabled())
                self.assertFalse(w.zero_both.isEnabled())
                for kind,path,button in (("steps",rec.steps_path,w.save_steps),
                                         ("full",rec.stream_path,w.save_full)):
                    out=Path(d)/("review_"+kind+".csv")
                    with patch.object(QFileDialog,"getSaveFileName",return_value=(str(out),"CSV")):
                        button.click()
                    self.assertEqual(out.read_bytes(),path.read_bytes())
                self.assertEqual(sum(r["kind"]=="level" for r in rec.read_steps()),4)
                self.assertIs(w.recording,rec)
                self.assertIs(rec.stream,stream)
                self.assertIs(p.controller,controller)
                self.assertEqual((controller.state,controller.goal,p.sent,controller.run_id),before)
                self.assertTrue(p.armed)

                # A modal picker may dispatch timers or other actions: reject
                # export if the movement state changes before it closes.
                cancelled=Path(d)/"review_moving.csv"
                def returning(*args,**kwargs):
                    p._floor()
                    return str(cancelled),"CSV"
                with patch.object(QFileDialog,"getSaveFileName",side_effect=returning):
                    w.save_steps.click()
                self.assertFalse(cancelled.exists())
                self.assertIn("state or session changed",w.msg.text())
                self.assertEqual(p.level_progress.styleSheet(),"")
                tick()
                self.assertTrue(w.tabs.isTabEnabled(3))
                self.assertFalse(w.save_full.isEnabled())
                self.assertFalse(w.save_steps.isEnabled())
                self.assertTrue(w.global_hold.isEnabled())
                until(lambda:p.controller.state=="idle" and p.sent==(0,)*6)
                self.assertTrue(w.save_steps.isEnabled())
                self.assertEqual(w.table.rowCount(),rec.steps+rec.snapshots)
                self.assertIs(w.recording,rec)
                w.tabs.setCurrentIndex(2)
                self.assertTrue(p.distance_btn.isEnabled(),p.calibration_label.text())
                # Range check starts from parked, reuses discovery, returns
                # automatically and leaves the usable calibration intact.
                saved_calibration=(list(controller.calibration),controller.calibration_run,
                                   controller.calibration_ceiling,list(controller.calibration_scout))
                switch_page(0)
                self.assertTrue(p.range_btn.isEnabled())
                p.range_btn.click()
                self.assertEqual(controller.mode,"range")
                self.assertFalse(p.range_btn.isEnabled())
                self.assertIn("#c45a00",p.level_progress.styleSheet())
                switch_page(2)
                until(lambda:controller.state=="done")
                self.assertEqual(p.sent,(0,)*6)
                self.assertAlmostEqual(controller.range_result[0],205)
                self.assertIn("plateau",p.range_result_label.text())
                self.assertIn("205.0 mm",p.range_result_label.text())
                self.assertEqual((controller.calibration,controller.calibration_run,
                                  controller.calibration_ceiling,controller.calibration_scout),saved_calibration)
                self.assertTrue(p.distance_btn.isEnabled())
                switch_page(2)
                p.distance_btn.click()
                self.assertEqual(p.level_progress.styleSheet(),"")
                self.assertIn("Adjustment",p.distance_details.text())
                switch_page(0)
                until(lambda:p.controller.state=="done")
                switch_page(1)
                self.assertTrue(all("recorded" in cells[2].text() for cells in p.level_cells))
                self.assertEqual(p.sent,(0,)*6)
                self.assertEqual(p.controller.distance_failures,0)
                session=w.recording
                self.assertIsNotNone(session)
                p._disarm()
                self.assertFalse(p.armed)
                for path in (session.stream_path,session.steps_path):
                    with path.open(newline="") as f:
                        rows=list(csv.DictReader(f))
                    self.assertTrue(rows)
                    self.assertTrue(all(r["measurement_source"]=="simulated" for r in rows))
                    self.assertTrue(all(r["output_mode"]=="twin_offline" for r in rows))
                    self.assertTrue(all(r["test_endpoint"]=="offline" for r in rows))
                with session.steps_path.open(newline="") as f:
                    steps=list(csv.DictReader(f))
                self.assertEqual(sum(r["kind"]=="level" for r in steps),4)
                first_level=next(i for i,r in enumerate(steps) if r["kind"]=="level")
                endpoint=next(i for i,r in enumerate(steps) if r["kind"]=="scout_end")
                self.assertLess(endpoint,first_level)
                recontact=next(i for i,r in enumerate(steps) if r["kind"]=="scout_recontact")
                self.assertLess(recontact,endpoint)
                parked=next(i for i,r in enumerate(steps) if r["kind"]=="scout_parked")
                self.assertLess(endpoint,parked)
                self.assertLess(parked,first_level)
                self.assertTrue(all(r["stable"].lower() in ("false","0") for r in steps if r["kind"]=="scout_ramp"))
                self.assertTrue(any(r["kind"]=="pressure_step" for r in steps))
                range_rows=[r for r in steps if r["pressure_mode"]=="range"]
                end=next(r for r in range_rows if r["kind"]=="scout_end")
                self.assertAlmostEqual(float(end["contact_endpoint_mm"]),205)
                self.assertIn("plateau",end["contact_endpoint_reason"])
                self.assertEqual(range_rows[-1]["kind"],"return")
                ds=[r for r in steps if r["kind"]=="distance_step"]
                self.assertGreater(len(ds),30)
                self.assertEqual({r["pressure_direction"] for r in ds},{"up","down"})
                self.assertTrue(any(float(r["pressure_target_height_mm"])==15 for r in ds))
                self.assertTrue(all(abs(float(r["distance_height_error_mm"]))<=2 for r in ds))
                self.assertTrue(all(float(r["estimated_level_span_mm"])<=2 for r in ds))
                self.assertTrue(all(r["distance_seed_mbar_5"]!="" for r in ds))
                self.assertTrue(all(r["distance_adjustment_count"]!="" for r in ds))
                self.assertTrue(w.save_steps.isEnabled())
                saved=Path(d)/"twin_steps.csv"
                session.export("steps",saved)
                self.assertEqual(saved.read_bytes(),session.steps_path.read_bytes())
                loaded=p._read_calibration(saved,controller.cfg)
                self.assertEqual(loaded["anchors"],saved_calibration[0])
                self.assertEqual(loaded["scout"],saved_calibration[3])
            finally:
                w.close()
