"""Direct CSV validation: real lookup parity, offline plant + mock live GUI, no I/O."""
import csv
import hashlib
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.platform_measurement_tester.dtop_validation import read_table, make_plan
from tools.platform_measurement_tester.pressure import Controller, Settings, Sample, ZERO
from tools.platform_measurement_tester.simulator_runner import Harness
from tools.platform_measurement_tester.realistic_simulator import load_model
from tools.platform_measurement_tester.dtop_reference import cfg_SuspendedPlatformMdx as cfg_ref
from tools.platform_measurement_tester.dtop_reference import kinematics_V3 as kin_ref
from tools.platform_measurement_tester.dtop_reference import d_to_p as dtop_ref

FIXTURE=Path(__file__).resolve().parents[1]/"examples/wheelchair_DtoP_experimental_20261218.csv"
EXPECTED="b4ddcd86998ad09dad6d7988d783b973d3d6bf573b910548d5ff89df04f9005d"
# Mock an installed POC checkout using the actual reference source, never a
# live hardware connection. Production live path cannot use the fallback.
MOCK_POC={
    "kinematics.cfg_SuspendedPlatformMdx":cfg_ref,
    "kinematics.kinematics_V3":kin_ref,
    "output.d_to_p":dtop_ref,
}


class DtopCoreTests(unittest.TestCase):
    def setUp(self):
        self.table=read_table(FIXTURE)

    def test_lookup_parity_for_all_targets_and_loads(self):
        self.assertEqual(self.table.sha256,EXPECTED)
        self.assertEqual(len(self.table.loads),12)
        for payload in (0,50,83,100,150):
            with self.subTest(payload=payload):
                settings=Settings(payload=payload)
                with patch.dict(sys.modules,MOCK_POC):
                    plan=make_plan(self.table,settings,10,30,45,offline=False)
                self.assertIn("Installed POC",plan.geometry)
                self.assertEqual(len(plan.points),11)
                self.assertEqual(plan.equivalent_load,(40+payload)/6)
                self.assertEqual([p.height for p in plan.points],[10,15,15.5,20,25,30,25,20,15.5,15,10])
                self.assertEqual([p.direction for p in plan.points],["up"]*6+["down"]*5)
                cfg=cfg_ref.PlatformConfig();kin=kin_ref.Kinematics()
                kin.set_geometry(cfg.base_coords,cfg.platform_coords,kin_ref.PlatformParams(
                    cfg.MUSCLE_MIN_LENGTH,cfg.MUSCLE_MAX_LENGTH,cfg.FIXED_HARDWARE_LENGTH,cfg.LIMITS_1DOF_TRANFORM),
                    cfg.PLATFORM_CLEARANCE_OFFSET,cfg.MUSCLE_EXTENSION_RESERVE)
                lookup=dtop_ref.DistanceToPressure(251,1000);lookup.load_data(str(FIXTURE))
                lookup.set_load((40+payload)/6)
                import numpy as np
                for p in plan.points:
                    lengths=kin.muscle_lengths([0,0,p.height-4-kin.PLATFORM_MID_HEIGHT,0,0,0])
                    self.assertEqual(p.compressions,tuple(1000-v for v in lengths))
                    expected=np.rint(lookup._lookup_branch_pressures(np.array(p.compressions))[int(p.direction=="down")]).astype(int)
                    self.assertEqual(tuple(expected),p.words)
                if payload==83:
                    self.assertEqual(plan.points[2].words,(1893,1930,1893,1930,1893,1854))

    def test_validation_rejects_corruption_bounds_and_saturation(self):
        with tempfile.TemporaryDirectory() as d:
            bad=Path(d)/"bad.csv"
            raw=FIXTURE.read_text()
            for value in ("utc,kind\n2026,level\n",raw.replace("0,","nan,",1),
                          raw.splitlines()[0]+"\n0,0\n"):
                bad.write_text(value)
                with self.assertRaises(ValueError):read_table(bad)
        cfg=Settings(payload=83)
        for start,end,stop,kw in [(30,10,45,{}),(10,30,30,{}),(10,30,205,{}),(10,30,45,{"observed_ceiling":40})]:
            with self.assertRaises(ValueError):make_plan(self.table,cfg,start,end,stop,offline=True,**kw)
        with self.assertRaisesRegex(ValueError,"pressure ceiling"):
            make_plan(self.table,Settings(payload=150),10,180,195,offline=True)

    def test_direct_sweep_uses_exact_vectors_and_records_large_misses(self):
        cfg=Settings(payload=83,dwell=1)
        plan=make_plan(self.table,cfg,10,30,45,offline=True)
        c=Controller(cfg)
        c.start_dtop(plan,0,Sample(0,0,0,True))
        self.assertFalse(c.calibration)
        time_s=0
        for i,p in enumerate(plan.points):
            self.assertEqual(c.goal,p.words)
            self.assertEqual(c.direction,p.direction)
            # Deliberately miss the target by 8 mm; no levelling correction.
            h=p.height+8
            s=Sample(h,0,0,True,(h,h+2,h-1))
            c.tick(time_s,s,s,p.words);time_s+=1.1
            c.tick(time_s,s,s,p.words);time_s+=.1
        self.assertEqual(c.action,"dtop_return")
        self.assertEqual(c.goal,ZERO)
        parked=Sample(0,0,0,True)
        c.tick(time_s,parked,parked,ZERO)
        c.tick(time_s+1.1,parked,parked,ZERO)
        self.assertEqual(c.state,"done")
        steps=[e for e in c.take_events() if e["kind"]=="dtop_step"]
        self.assertEqual(len(steps),len(plan.points))
        self.assertEqual(c.dtop_failures,11)
        for e,p in zip(steps,plan.points):
            self.assertEqual(e["sent"],p.words)
            self.assertEqual(e["dtop_branch"],p.direction)
            self.assertEqual(e["dtop_compressions"],p.compressions)
            self.assertAlmostEqual(e["dtop_mean_error_mm"],8+1/3)
            self.assertEqual(e["dtop_sha256"],EXPECTED)

    def test_faults_hold_last_sent_and_partial_data(self):
        cfg=Settings(payload=0)
        plan=make_plan(self.table,cfg,10,30,45,offline=True)
        for s in (None,Sample(-2,0,0),Sample(10,6,0),Sample(45,0,0)):
            with self.subTest(s=s):
                c=Controller(cfg);c.start_dtop(plan,0,Sample(0,0,0,True))
                sent=(100,)*6
                c.tick(.1,s,None,sent)
                self.assertEqual(c.state,"fault")
                self.assertEqual(c.goal,sent)
                self.assertEqual(c.take_events()[-1]["kind"],"fault")
        c=Controller(cfg);c.start_dtop(plan,0,Sample(0,0,0,True))
        sent=c.goal;s=Sample(8,0,0,False)
        c.tick(1,s,None,sent);c.tick(50,s,None,sent)
        self.assertEqual(c.state,"fault")
        self.assertEqual(c.take_events()[-1]["kind"],"unsettled")

    def test_realistic_simulator_both_payloads_and_ranges(self):
        for payload in (0,83):
            for high,stop,count in ((30,45,11),(140,160,33)):
                with self.subTest(payload=payload,high=high),patch("socket.socket",side_effect=AssertionError("network output")):
                    cfg=Settings(payload=payload)
                    plan=make_plan(self.table,cfg,10,high,stop,offline=True)
                    h=Harness(cfg,"nominal",load_model());c=h.controller
                    c.start_dtop(plan,h.now,h.avg)
                    while c.state not in ("done","fault","held") and h.now<1000:h.step()
                    self.assertEqual(c.state,"done",c.status)
                    self.assertEqual(len(c.dtop_results),count)
                    self.assertEqual(h.sent,ZERO)
                    self.assertEqual(h.contact_losses,0)
                    self.assertFalse(c.calibration)
                    self.assertTrue(all(r["status"] in ("within tolerance","outside tolerance") for r in c.dtop_results))
                    self.assertEqual(c.dtop_failures,count) # known fitted simulator lacks independent channel trim

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PyQt5.QtWidgets import QApplication,QMessageBox,QFileDialog
    from tools.platform_measurement_tester.app import Tester
    from tools.platform_measurement_tester.protocols import EncoderFrame
except ImportError:
    QApplication=None


@unittest.skipIf(QApplication is None,"PyQt5 unavailable")
class DtopGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_live_mock_workflow_no_calibration_and_saved_metadata(self):
        class Link:
            def __init__(self,ip,root):self.words=[];self.closed=False
            def poll(self,now):pass
            def actual(self,now):return None
            def send(self,words):self.words.append(words)
            def close(self):self.closed=True
        clock=[1000.]
        with tempfile.TemporaryDirectory() as d,patch("time.monotonic",side_effect=lambda:clock[0]), \
             patch.object(QMessageBox,"question",return_value=QMessageBox.Yes), \
             patch.object(QMessageBox,"warning",return_value=QMessageBox.Yes), \
             patch.dict(sys.modules,MOCK_POC):
            w=Tester(Path(d)/"config.json",live=True,link_factory=Link);w.timer.stop()
            p=w.pressure;page=p.dtop_page
            def feed(height):
                w.eh.clear();w.ah.clear()
                for i in range(45):
                    t=clock[0]-2.2+i*.05
                    w.eh.add(t,EncoderFrame((-height,0,0,0,0,0),i*50));w.ah.add(t,(0,0,0))
            try:
                self.assertIn("28.0.0",w.windowTitle())
                w.invert.setChecked(True);p.payload.setValue(83)
                feed(0);w._zero(True,True)
                p._arm();self.assertTrue(p.armed,w.msg.text())
                self.assertFalse(p.distance_btn.isEnabled())
                self.assertFalse(page.start_btn.isEnabled())
                with patch.object(QFileDialog,"getOpenFileName",return_value=(str(FIXTURE),"CSV")):
                    page.open()
                self.assertTrue(page.start_btn.isEnabled())
                c=p.controller;plan=page.plan()
                page.run()
                self.assertEqual(c.mode,"dtop")
                self.assertFalse(c.calibration)
                # Actual GUI timers + mock Festo transport; emulate settled
                # physical lift with deliberate >5 mm tracking error.
                while c.state not in ("done","fault","held") and clock[0]<1500:
                    clock[0]+=.051
                    target=c.targets[c.level_index] if c.action=="dtop_point" else 0
                    feed(target+7 if target and p.sent==c.goal else 0)
                    w._tick()
                self.assertEqual(c.state,"done",c.status)
                self.assertEqual(len(page.rows),11)
                self.assertTrue(page.results_btn.isEnabled())
                rec=w.recording
                rows=[r for r in rec.read_steps() if r["kind"]=="dtop_step"]
                self.assertEqual(len(rows),11)
                for row,pt in zip(rows,plan.points):
                    self.assertEqual(row["measurement_source"],"physical")
                    self.assertEqual(row["dtop_sha256"],EXPECTED)
                    self.assertEqual(row["dtop_branch"],pt.direction)
                    self.assertEqual(float(row["pressure_target_height_mm"]),pt.height)
                    self.assertEqual(tuple(int(row[f"command_mbar_{i}"]) for i in range(6)),pt.words)
                    self.assertEqual(tuple(int(row[f"dtop_contraction_mm_{i}"]) for i in range(6)),pt.compressions)
                    self.assertAlmostEqual(float(row["dtop_mean_error_mm"]),7)
                    self.assertEqual(row["read_mbar_0"],"")
                    self.assertEqual(row["pressure_status"],"outside tolerance")
                self.assertTrue(p.save_test_btn.isEnabled())
                self.assertTrue(p._disarm())
                self.assertTrue(page.results_btn.isEnabled())
            finally:w.close()

    def test_realistic_and_basic_twin_gui_no_network(self):
        for realistic,payload in ((None,0),("nominal",83)):
            with self.subTest(realistic=realistic),tempfile.TemporaryDirectory() as d:
                clock=[1000.]
                with patch("time.monotonic",side_effect=lambda:clock[0]), \
                     patch.object(QMessageBox,"question",return_value=QMessageBox.Yes), \
                     patch.object(QMessageBox,"warning",return_value=QMessageBox.Yes), \
                     patch("socket.socket",side_effect=AssertionError("unexpected network I/O")):
                    w=Tester(Path(d)/"config.json",twin=True,realistic=realistic);w.timer.stop()
                    p=w.pressure;page=p.dtop_page
                    try:
                        p.payload.setValue(payload)
                        p._arm();self.assertTrue(p.armed,p.status.text())
                        with patch.object(QFileDialog,"getOpenFileName",return_value=(str(FIXTURE),"CSV")):
                            page.open()
                        page.run();c=p.controller
                        self.assertEqual(c.mode,"dtop",page.status.text())
                        self.assertFalse(c.calibration)
                        while c.state not in ("done","fault","held") and clock[0]<1500:
                            clock[0]+=.051;w._tick()
                        self.assertEqual(c.state,"done",c.status)
                        self.assertEqual(len(page.rows),11)
                        self.assertEqual(p.sent,ZERO)
                        rows=[z for z in w.recording.read_steps() if z["kind"]=="dtop_step"]
                        self.assertEqual(len(rows),11)
                        self.assertTrue(all(z["measurement_source"]=="simulated" for z in rows))
                        self.assertTrue(all(z["dtop_sha256"]==EXPECTED for z in rows))
                        self.assertTrue(all(z["dtop_branch"]==z["pressure_direction"] for z in rows))
                        # A single saved file is enough to reopen the result plots.
                        from tools.platform_measurement_tester.dtop_ui import ResultsDialog
                        dlg=ResultsDialog(page,page.rows,"offline test");dlg.show();self.app.processEvents()
                        self.assertFalse(dlg.grab().isNull());dlg.close()
                        self.assertTrue(p._disarm())
                        with patch.object(QFileDialog,"getOpenFileName",return_value=(str(w.current.steps_path),"CSV")), \
                             patch.object(ResultsDialog,"exec_",return_value=0) as show:
                            page.open_results()
                        show.assert_called_once()
                    finally:w.close()
