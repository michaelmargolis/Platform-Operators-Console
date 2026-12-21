"""Distance calibration, directional feedback and limit regressions."""
import unittest
from tools.platform_measurement_tester.distance import (
    DEFAULT_POINTS, calibration_seed, level_span, target_heights)
from tools.platform_measurement_tester.pressure import (
    Controller, Settings, Sample, ZERO, FL, interpolate_pressure, slew)
from tools.platform_measurement_tester.simulated_sensors import simulated_pose


class DistanceTests(unittest.TestCase):
    def test_target_grid_and_geometry(self):
        up=target_heights(198.)
        self.assertEqual(up[:5],[10,15,20,25,30])
        self.assertEqual(up[5:12],[40,50,60,70,80,90,100])
        self.assertEqual(up[-2:],[190,198])
        self.assertEqual(target_heights(12),[10,12])
        self.assertEqual(target_heights(30),[10,15,20,25,30])
        self.assertEqual(target_heights(100)[-1],100)
        self.assertAlmostEqual(level_span(.1,.1,DEFAULT_POINTS),2.61799,places=3)
        self.assertAlmostEqual(level_span(0,.1,DEFAULT_POINTS),1.91986,places=3)
        self.assertAlmostEqual(level_span(.1,0,DEFAULT_POINTS),1.39626,places=3)

    def test_interpolation_and_no_extrapolation(self):
        points=[(0,0),(1000,0),(1400,20),(2800,100)]
        anchors=[(20,(1350,1420,1420,1380,1380,1400)),(100,(2600,2900,2900,2750,2750,2800))]
        self.assertEqual(calibration_seed(anchors,points,60,interpolate_pressure,6000),
                         (1975,2160,2160,2065,2065,2100))
        self.assertEqual(calibration_seed(anchors,points,10,interpolate_pressure,6000)[FL],1200)
        with self.assertRaises(ValueError):
            calibration_seed(anchors,points,101,interpolate_pressure,6000)

    def calibrated(self):
        c=Controller(Settings(dwell=1,timeout=10,step=250))
        now=0.
        c.start("level",now,Sample(0,0,0,True))
        for i in range(2000):
            now+=2
            words=slew(c.sent,c.goal,50) if c.action=="scout_descent" else c.goal
            s=Sample(*simulated_pose(words),True)
            c.tick(now,s,s,words)
            if c.state in ("reseat","next_level"):c.continue_levels(now,s)
            elif c.state=="manual_measure":
                c.record_manual(now,s,s,{"FL":s.height+6,"FR":s.height+6,"RC":s.height+6})
            elif c.state=="held":break
            elif c.state=="fault":self.fail(c.status)
        else:self.fail("calibration timed out")
        self.assertEqual(len(c.calibration),4)
        c.return_floor(now)
        c.tick(now+1,Sample(0,0,0,True),Sample(0,0,0,True),ZERO)
        c.tick(now+3,Sample(0,0,0,True),Sample(0,0,0,True),ZERO)
        self.assertEqual(c.state,"idle")
        c.take_events()
        return c,now+3

    def test_directional_feedback_with_hysteresis(self):
        c,now=self.calibrated()
        c.start("distance",now,Sample(0,0,0,True))
        events=[]
        # Descending branch shifts relative to the upward one, requiring
        # height and angle correction. All values are synthetic.
        for _ in range(3000):
            now+=2
            h,r,p=simulated_pose(c.goal)
            if c.direction=="down" and c.goal!=ZERO:
                h=max(0,h-3)
                r+=.12
                p-=.15
            s=Sample(h,r,p,True)
            c.tick(now,s,s,c.goal)
            events+=c.take_events()
            if c.state=="done":break
            self.assertNotEqual(c.state,"fault",c.status)
        else:self.fail(c.status)
        rows=[e for e in events if e["kind"]=="distance_step"]
        self.assertGreater(len(rows),30)
        self.assertEqual({e["direction"] for e in rows},{"up","down"})
        self.assertTrue(all(abs(e["height_error_mm"])<=2 for e in rows))
        self.assertTrue(all(e["level_span_mm"]<=2 for e in rows))
        self.assertTrue(any(e["distance_adjustments"]>0 and e["direction"]=="down" for e in rows))
        self.assertTrue(all(max(e["sent"])<=c.cfg.ceiling for e in rows))
        self.assertTrue(all(e["sample"].height<c.contact_ceiling for e in rows))
        self.assertTrue(all(abs(v-b)<=c.cfg.trim_limit for e in rows
                            for v,b in zip(e["sent"],e["distance_seed"])))
        self.assertEqual(c.goal,ZERO)
        self.assertEqual(c.distance_failures,0)
        first_run=c.run_id
        anchor_run=c.calibration_run
        self.assertTrue(all(e["test_run"]==first_run and e["calibration_run"]==anchor_run for e in rows))
        c.start("distance",now+1,Sample(0,0,0,True))
        self.assertEqual(c.calibration_run,anchor_run)
        self.assertEqual(c.run_id,first_run+1)

    def test_skip_second_probe_when_only_height_remains(self):
        c,now=self.calibrated()
        c.start("distance",now,Sample(0,0,0,True))
        c.action="probe_roll";c.probe_amount=50;c.probe_from=Sample(8,.2,.2,True)
        c.sent=c.goal
        c._distance_settled(now+5,Sample(8,.01,.02,True),5)
        self.assertEqual(c.action,"distance_height")
        self.assertEqual(c.jac,[])
        self.assertTrue(all(a-b==c.goal[5]-c.sent[5] for a,b in zip(c.goal,c.sent)))

    def test_missing_calibration_stale_and_contact_margin(self):
        c=Controller(Settings())
        with self.assertRaises(ValueError):
            c.start("distance",0,Sample(0,0,0,True))
        for s in (None,Sample(205,0,0,True),Sample(-2,0,0,True)):
            c,now=self.calibrated()
            c.start("distance",now,Sample(0,0,0,True))
            c.tick(now+.1,s,s,(100,)*6)
            self.assertEqual(c.state,"fault")
            self.assertEqual(c.goal,(100,)*6)

    def test_new_anchor_test_invalidates_old_calibration(self):
        c,now=self.calibrated()
        c.start("level",now,Sample(0,0,0,True))
        self.assertFalse(c.calibration)
        self.assertIsNone(c.calibration_ceiling)

    def test_recorded_20mm_probe_pair_prioritises_level(self):
        # 16 December, point 3: do not expend the remaining budget on
        # common pressure while the probes have left a large tilt error.
        c=Controller(Settings(distance_start=20,distance_end=20))
        c.calibration=[(20,(1469,1518,1518,1573,1573,1530)),(73.2,(2071,)*6)]
        c.calibration_scout=[(0,0),(1200,10),(1530,20)]
        c.calibration_ceiling=200
        c.start("distance",0,Sample(0,0,0,True))
        for i,(h,r,p,action) in enumerate([
            (20.41,-.090773,-.121937,"probe_roll"),
            (21.,-.091371,-.243712,"probe_pitch"),
            (21.68049,-.153282,-.223766,"trim")]):
            c.sent=c.goal
            c._distance_settled(10*i,Sample(h,r,p,True),5)
            self.assertEqual(c.action,action)
        self.assertEqual(c.goal[5],1530)
        self.assertTrue(c._distance_allowed(c.goal))
        c.sent=c.goal
        c._distance_settled(30,Sample(22,0,0,True),5)
        self.assertEqual(c.action,"distance_height")
        self.assertEqual(len(c.jac),2)
        self.assertLess(c.goal[5],1530)

    def test_bounded_grid_and_partial_range(self):
        self.assertEqual(target_heights(44,start=25),[25,30,40,44])
        self.assertEqual(target_heights(105,start=95),[95,100,105])
        self.assertEqual(target_heights(20,start=20),[20])
        with self.assertRaises(ValueError):target_heights(19,start=20)
        c,now=self.calibrated()
        c.cfg.distance_start=15;c.cfg.distance_end=30
        c.start("distance",now,Sample(0,0,0,True))
        self.assertEqual(c.targets,[15,20,25,30,25,20,15])

    def test_provisional_csv_knots_are_opt_in_and_not_anchors(self):
        import csv,json,tempfile
        from pathlib import Path
        from tools.platform_measurement_tester.distance import read_calibration
        rows=[]
        for kind,i,h,pressure,status in [
            ("scout_ramp",1,10,1200,"moving"),("level_result",1,20,1445,"preferred"),
            ("level",1,20.6,1445,"unsuccessful"),("scout_ramp",2,41,2045,"moving"),
            ("level",2,73.2,2071,"acceptable"),("level",3,143.8,3196,"preferred"),
            ("level_result",4,199.865,4445,"preferred: backoff")]:
            rows.append(dict(kind=kind,pressure_mode="level",pressure_test_run=1,
                pressure_direction="up",pressure_level=i,pressure_status=status,stable=True,
                measurement_source="physical",payload_kg=0,reference="FL",encoder_sign=-1,
                encoder_channel=0,axis_map="X,Y,Z",geometry=json.dumps(DEFAULT_POINTS),
                encoder_height_mm=h,encoder_contact_status="within configured range",
                contact_endpoint_mm=206.2,contact_range_ceiling_mm=201.2,
                level_target_roll_deg=0,level_target_pitch_deg=0,roll_delta_deg=0,pitch_delta_deg=0,
                **{f"command_mbar_{j}":pressure for j in range(6)}))
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"pressure_steps.csv"
            with path.open("w",newline="") as f:
                writer=csv.DictWriter(f,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)
            cfg=Settings()
            data=read_calibration(path,cfg,simulated=False,points=DEFAULT_POINTS,
                axis_map="X,Y,Z",channel=0,lookup=interpolate_pressure)
            self.assertNotIn((2045,41),data["scout"])
            c=Controller(cfg);c.use_calibration(data)
            self.assertEqual(c.sweep_high(),143.8)
            data["selected_seeds"]=data["seeds"];c.use_calibration(data)
            self.assertEqual(len(c.calibration),2)
            self.assertEqual(len(c.seed_points),4)
            self.assertEqual(c.sweep_high(),195)
            self.assertEqual(c.goal,ZERO)
            c.start("distance",0,Sample(0,0,0,True))
            self.assertEqual(max(c.targets),195)
