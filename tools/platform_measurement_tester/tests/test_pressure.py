import unittest
from collections import deque
from tools.platform_measurement_tester.pressure import (
    Controller, Settings, Sample, FL, ZERO, corrected_manual, slew, interpolate_pressure, ROLL, PITCH, MAX_HIGHEST_BACKOFFS)


class TestPressure(unittest.TestCase):
    def test_plate_offset(self):
        self.assertEqual(corrected_manual(86),(80.,80.))
        self.assertEqual(corrected_manual(86,6,4),(80.,76.))
        self.assertEqual(corrected_manual(None),(None,None))
        with self.assertRaises(ValueError):corrected_manual(4)

    def test_lookup_and_slew(self):
        self.assertEqual(interpolate_pressure([(0,0),(100,0),(200,20),(300,30)],25),250)
        with self.assertRaises(ValueError):interpolate_pressure([(0,0),(200,20)],25)
        self.assertEqual(slew(ZERO,(100,)*6,15),(15,)*6)

    @staticmethod
    def plant(words):
        # Example synthetic, not a platform model. Encoder ceases changing
        # when the follower loses contact. Changes in other channels affect
        # both inclination and height independently of FL pressure.
        p=words[FL]
        other=[v-p for v in words]
        h=max(0,min(205,(p-1200)*.06+sum(other)*.0005))
        if h<.5:return Sample(h,0,0,True)
        roll=.4+sum(v*w for v,w in zip(other,ROLL))*.002
        pitch=.65+sum(v*w for v,w in zip(other,PITCH))*.004
        return Sample(h,roll,pitch,True)

    def drive(self,c,goal_states=None):
        now=0; events=[]
        for _ in range(1000):
            now+=c.cfg.dwell+1
            words=slew(c.sent,c.goal,100) if c.action=="scout_descent" else c.goal
            s=self.plant(words)
            c.tick(now,s,s,words);events.extend(c.take_events())
            if c.state in ("reseat","next_level"):
                c.continue_levels(now,s)
            elif c.state=="manual_measure":
                self.assertEqual(c.goal[FL],c.base[FL])
                c.record_manual(now,s,s,{"FL":s.height+6,"FR":s.height+6.2,"RC":s.height+5.8})
                events.extend(c.take_events())
            elif c.state in ("held","fault","done"):
                return events,now
            self.assertTrue(all(0<=x<=c.cfg.ceiling for x in c.goal))
        self.fail("Sequence did not stop")

    def test_four_point_scout_and_level(self):
        cfg=Settings(dwell=2,timeout=10,preferred_time=90,relaxed_time=60)
        c=Controller(cfg)
        c.start("level",0,Sample(0,0,0,True))
        events,now=self.drive(c)
        self.assertEqual(c.state,"held",c.status)
        end=next(e for e in events if e["kind"]=="scout_end")
        self.assertAlmostEqual(end["end_height"],205)
        self.assertIn("plateau",end["end_reason"])
        levels=[e for e in events if e["kind"]=="level"]
        self.assertEqual(len(levels),4)
        onset=next(e for e in events if e["kind"]=="scout_onset")
        peak=next(e for e in events if e["kind"]=="scout_peak")
        recontact=next(e for e in events if e["kind"]=="scout_recontact")
        self.assertLess(events.index(onset),events.index(peak))
        self.assertLess(events.index(peak),events.index(recontact))
        self.assertLess(events.index(recontact),events.index(end))
        self.assertGreaterEqual(end["end_height"]-recontact["sample"].height,1)
        self.assertLess(recontact["sent"][FL],peak["sent"][FL])
        self.assertFalse(any(e["kind"] in ("scout","scout_min") for e in events))
        parked=next(e for e in events if e["kind"]=="scout_parked")
        self.assertLess(events.index(onset),events.index(end))
        self.assertLess(events.index(end),events.index(parked))
        self.assertLess(events.index(parked),events.index(levels[0]))
        self.assertEqual(parked["sent"],ZERO)
        self.assertTrue(parked["sample"].stable)
        self.assertAlmostEqual(parked["sample"].height,0)
        self.assertTrue(all(e["direction"]=="up" for e in levels[:3]))
        ramps=[e for e in events[:events.index(end)] if e["kind"]=="scout_ramp"]
        self.assertTrue(all(not e["sample"].stable for e in ramps))
        for e in events[:events.index(end)]:
            if e["kind"] in ("scout_ramp","scout_onset","scout_peak","scout_recontact"):
                self.assertEqual(len(set(e["sent"])),1)
        self.assertEqual([e["level"] for e in levels],[1,2,3,4])
        self.assertAlmostEqual(levels[0]["target_mm"],20)
        self.assertLess(levels[-1]["target_mm"],200)
        self.assertTrue(all(e["status"] in ("preferred","acceptable") for e in levels),[e["status"] for e in levels])
        for e in levels:
            self.assertEqual(e["sent"][FL],e["initial_words"][FL])
            self.assertAlmostEqual(e["manual"]["FL"][1],e["sample"].height)
            self.assertAlmostEqual(e["manual"]["FR"][0]-e["manual"]["FR"][1],6)
        c.return_floor(now)
        c.tick(now+1,Sample(0,0,0),None,ZERO)
        c.tick(now+4,Sample(0,0,0),None,ZERO)
        self.assertEqual(c.state,"idle")

    def test_range_check_endpoint_and_return(self):
        # Exercise expected contact plateau, unexpected early plateau and
        # pressure ceiling without a plateau. None is proof of disengagement.
        for limit,ceiling,reason in ((205,6000,"near-end plateau"),
                                     (120,6000,"early plateau"),
                                     (205,3000,"pressure ceiling"),
                                     (205,1000,"pressure ceiling")):
            with self.subTest(limit=limit,ceiling=ceiling):
                c=Controller(Settings(ceiling=ceiling,dwell=1,timeout=8))
                c.calibration=[(20,(1500,)*6),(100,(3000,)*6)]
                c.calibration_ceiling=200
                c.calibration_run=42
                c.calibration_scout=[(0,0),(1500,20)]
                before=(list(c.calibration),c.calibration_ceiling,c.calibration_run,list(c.calibration_scout))
                c.start("range",0,Sample(0,0,0,True))
                self.assertEqual(c.action,"scout_ramp")
                self.assertEqual(c.command_slew,100)
                events=[]
                last=ZERO
                descending=False
                for i in range(1000):
                    words=slew(c.sent,c.goal,100) if c.action=="scout_descent" else c.goal
                    self.assertTrue(all(0<=p<=ceiling for p in words))
                    self.assertEqual(len(set(words)),1)
                    if descending:self.assertTrue(all(b<=a for a,b in zip(last,words)))
                    h=max(0,min(limit,(words[FL]-1200)*.06))
                    sample=Sample(h,0,0,True)
                    c.tick(i*2+1,sample,sample,words)
                    events.extend(c.take_events())
                    if c.action in ("scout_descent","range_return"):descending=True
                    last=words
                    if c.state in ("done","fault"):break
                self.assertEqual(c.state,"done",c.status)
                self.assertEqual(c.goal,ZERO)
                ends=[e for e in events if e["kind"]=="scout_end"]
                self.assertEqual(len(ends),1)
                endpoint=ends[0]
                self.assertEqual(endpoint["mode"],"range")
                self.assertFalse(endpoint["sample"].stable)
                self.assertIn(reason,endpoint["end_reason"])
                self.assertEqual(c.range_result,(endpoint["end_height"],c.scout_peak_p,endpoint["end_reason"]))
                if endpoint["end_height"]>=1:
                    self.assertTrue(any(e["kind"]=="scout_recontact" for e in events))
                self.assertAlmostEqual(c.range_result[0],max(0,min(limit,(ceiling-1200)*.06)))
                self.assertEqual(events[-1]["kind"],"return")
                self.assertFalse(any(e["kind"] in ("level","level_result") for e in events))
                self.assertEqual((c.calibration,c.calibration_ceiling,c.calibration_run,c.calibration_scout),before)
                # A range check is informational, not a change to the
                # configured contact margin or qualification limits.
                self.assertEqual(c.contact_ceiling,c.cfg.approx_end-c.cfg.margin)

    def test_range_check_guards_and_abort(self):
        for reading in (None,Sample(-1,0,0),Sample(25,6,0),Sample(216,0,0)):
            with self.subTest(reading=reading):
                c=Controller(Settings())
                c.start("range",0,Sample(0,0,0,True))
                c.tick(.5,reading,None,(50,)*6)
                self.assertEqual(c.state,"fault")
                self.assertEqual(c.goal,(50,)*6)
                self.assertIsNone(c.range_result)
        c=Controller(Settings())
        for invalid in (None,Sample(2,0,0,True),Sample(0,0,0,False)):
            with self.assertRaises(ValueError):c.start("range",0,invalid)
        c.sent=(100,)*6
        with self.assertRaises(ValueError):c.start("range",0,Sample(0,0,0,True))
        c.sent=ZERO
        c.start("range",0,Sample(0,0,0,True))
        c.tick(.5,Sample(0,0,0),None,(50,)*6)
        c.hold()
        c.tick(10,Sample(0,0,0),None,(50,)*6)
        self.assertEqual(c.state,"held")
        self.assertEqual(c.goal,(50,)*6)
        self.assertIsNone(c.range_result)

    def test_range_return_does_not_claim_parked_if_encoder_still_high(self):
        c=Controller(Settings(dwell=1,timeout=5))
        c.mode="range"
        c.range_result=(205.,4700,"near-end plateau (contact lost or equilibrium)")
        c._request(ZERO,"range_return",0)
        sample=Sample(205,0,0,True)
        c.tick(1,sample,sample,ZERO)
        c.tick(7,sample,sample,ZERO)
        self.assertEqual(c.state,"fault")
        self.assertIn("Parked position not confirmed",c.status)
        self.assertEqual(c.goal,ZERO)
        self.assertEqual(c.range_result[0],205.)

    def test_ramp_skips_dwell_freezes_at_actual_pressure(self):
        c=Controller(Settings(dwell=5,step=100,slew=300,discovery_slew=100))
        z=Sample(0,0,0,True)
        c.start("level",0,z)
        c.tick(1,z,z,(100,)*6)
        self.assertEqual(c.goal,(200,)*6)
        moving=Sample(1.1,.4,.5,False)
        c.tick(1.3,moving,None,(130,)*6)
        self.assertEqual(c.action,"scout_ramp")
        self.assertEqual(c.goal,(200,)*6)
        self.assertEqual(c.scout_onset,(1.1,130))
        self.assertEqual(c.command_slew,100)
        # Continuous pressure movement into a flat encoder reading; no
        # wait for a stable sample, even at the top.
        c.scout_trace.clear()
        c.sent=(4000,)*6;c._request((4200,)*6,"scout_ramp",2)
        top=Sample(205,0,0,False)
        for t,p in ((2,4000),(2.5,4050),(3,4100),(3.3,4130)):
            c.tick(t,top,None,(p,)*6)
        self.assertEqual(c.action,"scout_peak")
        self.assertEqual(c.goal,(4130,)*6)
        c.tick(4.9,top,None,c.goal)
        self.assertEqual(c.action,"scout_descent")
        self.assertEqual(c.command_slew,100)
        self.assertLess(c.goal[FL],4130)
        c.tick(5.1,Sample(203.8,0,0),None,(4110,)*6)
        self.assertEqual(c.action,"scout_descent")
        c.tick(5.4,Sample(203.5,0,0),None,(4080,)*6)
        self.assertEqual(c.scout_recontact,(203.5,4080))
        self.assertEqual(c.end_height,205)
        self.assertEqual(len(c.qualified),0)

    def test_low_discovery_faults(self):
        for s in (None,Sample(-1,0,0),Sample(1,6,0),Sample(201,0,0)):
            with self.subTest(sample=s):
                c=Controller(Settings())
                c.start("level",0,Sample(0,0,0,True))
                c.tick(.5,s,s,(50,)*6)
                self.assertEqual(c.state,"fault")
                self.assertEqual(c.goal,(50,)*6)
        # A settled plateau after lift, but below the low target, is not
        # permission to keep increasing pressure up to the full ceiling.
        c=Controller(Settings(dwell=1))
        c.start("level",0,Sample(0,0,0,True))
        s=Sample(10,0,0,True)
        for n in range(40):
            c.tick(n,s,s,c.goal)
            if c.state=="fault":break
        self.assertEqual(c.state,"fault")
        self.assertIn("Encoder did not resume movement",c.status)
        self.assertLess(c.goal[FL],c.cfg.ceiling)

    def test_travel_rate_slow_near_measurements_and_park(self):
        c=Controller(Settings(slew=300,discovery_slew=100,travel_slew=900))
        c.start("level",0,Sample(0,0,0,True))
        self.assertEqual(c.command_slew,100)
        c.scout_phase="high";c.last_sample=Sample(20,0,0)
        self.assertEqual(c.command_slew,100)
        c.last_sample=Sample(90,0,0)
        self.assertEqual(c.command_slew,900)
        c.last_sample=Sample(185,0,0)
        self.assertEqual(c.command_slew,100)
        c.level_index=3;c.targets=[20,78,136,195];c.sent=(3000,)*6
        c._request((4500,)*6,"high_seek",1)
        c.last_sample=Sample(136,0,0)
        self.assertEqual(c.command_slew,900)
        c.last_sample=Sample(182,0,0)
        self.assertEqual(c.command_slew,300)
        c.last_sample=Sample(160,0,0);c.sent=(4300,)*6
        self.assertEqual(c.command_slew,300)
        for action in ("high_backoff","trim","probe_roll","approach","distance_height"):
            c._request((4200,)*6,action,2)
            self.assertEqual(c.command_slew,300)
        c.return_floor(3)
        self.assertEqual(c.command_slew,900)
        c.last_sample=Sample(29,0,0)
        self.assertEqual(c.command_slew,300)
        c.last_sample=None
        self.assertEqual(c.command_slew,300)
        c.last_sample=Sample(80,6,0)
        self.assertEqual(c.command_slew,300)

    def test_discovery_return_requires_fresh_parked_before_ascending(self):
        c=Controller(Settings(dwell=1,timeout=5))
        c.mode="level";c.targets=[20,78,136,194]
        c.scout=[(0,0),(1500,20),(4500,200)]
        c.level_index=-1;c._request(ZERO,"scout_return",0)
        c.tick(1,Sample(180,0,0),None,(2000,)*6)
        self.assertEqual(c.command_slew,900)
        c.tick(2,None,None,ZERO)
        self.assertEqual(c.command_slew,300)
        c.tick(3.1,None,None,ZERO)
        self.assertEqual(c.goal,ZERO)
        self.assertEqual(c.action,"scout_return")
        c.tick(4,Sample(3,0,0),Sample(0,0,0,True),ZERO)
        self.assertEqual(c.goal,ZERO)
        c.tick(4.1,Sample(0,0,0),Sample(0,0,0,True),ZERO)
        self.assertEqual(c.level_index,0)
        self.assertEqual(c.action,"level_travel")
        self.assertEqual(c.goal,(1500,)*6)
        self.assertEqual(c.take_events()[-1]["kind"],"scout_parked")
        # Never move upward if the instrument cannot confirm the return.
        c=Controller(Settings(dwell=1,timeout=5))
        c.mode="level";c._request(ZERO,"scout_return",0)
        c.tick(1,None,None,ZERO)
        c.tick(7,None,None,ZERO)
        self.assertEqual(c.state,"fault")
        self.assertEqual(c.goal,ZERO)

    def test_recontact_requires_stationary_in_range_reading(self):
        c=Controller(Settings(dwell=1))
        c.mode="level";c.level_index=1;c.targets=[20,80,140,190]
        c.contact_ceiling=200;c.sent=(4800,)*6;c.direction="down"
        c._request((2500,)*6,"reacquire",0)
        s=Sample(205,0,0,True)
        c.tick(.5,s,s,(4000,)*6)
        self.assertEqual(c.state,"waiting")
        c.tick(1,s,s,c.goal)
        c.tick(2.1,s,s,c.goal)
        self.assertEqual(c.state,"fault")
        self.assertIn("did not return inside contact",c.status)
        self.assertEqual(c.goal,(2500,)*6)

    def highest(self):
        c=Controller(Settings(dwell=1,timeout=10))
        c.mode="level";c.state="next_level";c.level_index=2
        c.targets=[20,78,136,193];c.end_height=206;c.contact_ceiling=201
        c.last_level_height=136
        c.scout=[(0,0),(1200,0),(3500,136),(4400,193),(4700,206)]
        c.sent=c.goal=(3500,)*6
        c.continue_levels(0,Sample(136,0,0,True))
        self.assertEqual(c.action,"high_seek")
        self.assertEqual(c.goal,(4400,)*6)
        return c

    def test_highest_193_target_206_overshoot_and_recontact(self):
        c=self.highest()
        plateau=Sample(206,0,0,True)
        c.tick(.1,plateau,None,(4200,)*6)
        self.assertEqual(c.action,"high_backoff")
        self.assertEqual(c.goal,(4100,)*6)
        c.tick(1,plateau,plateau,c.goal)
        c.tick(2.1,plateau,plateau,c.goal)
        self.assertEqual(c.goal,(4000,)*6)
        self.assertEqual(c.action,"high_backoff")
        # Height is now below the planned 193 mm but back in range.
        lower=Sample(187,0,0,True)
        c.tick(3,lower,lower,c.goal)
        c.tick(4.1,lower,lower,c.goal)
        self.assertEqual(c.state,"manual_measure",c.status)
        self.assertEqual(c.goal,(4000,)*6)
        self.assertEqual(c.targets[3],193)
        self.assertIn("187.0 mm",c.status)
        c.record_manual(4.2,lower,lower,{"FL":193,"FR":193,"RC":193})
        levels=[e for e in c.take_events() if e["kind"]=="level"]
        self.assertEqual(len(levels),1)
        self.assertEqual(levels[0]["sample"].height,187)
        self.assertEqual(levels[0]["target_mm"],193)
        self.assertIn("2 downward steps",levels[0]["reason"])
        self.assertEqual(c.qualified[-1][0],187)

    def test_highest_initial_undershoot_is_not_chased_upwards(self):
        c=self.highest()
        s=Sample(180,0,0,True)
        c.tick(1,s,s,c.goal);c.tick(2.1,s,s,c.goal)
        self.assertEqual(c.state,"manual_measure")
        self.assertEqual(c.goal,(4400,)*6)
        self.assertEqual(c.high_backoffs,0)

    def test_highest_trim_contact_loss_restarts_from_lower_fl(self):
        c=self.highest()
        high=Sample(192,.4,.65,True)
        c.tick(1,high,high,c.goal);c.tick(2.1,high,high,c.goal)
        self.assertEqual(c.action,"probe_roll")
        self.assertEqual(c.goal[FL],4400)
        # A trim that pushes the follower to the margin is interrupted.
        in_flight=c.goal
        c.tick(2.2,Sample(206,.4,.65,False),None,in_flight)
        self.assertEqual(c.action,"high_backoff")
        self.assertTrue(all(a-b==c.cfg.step for a,b in zip(in_flight,c.goal)))
        down=c.goal;lower=Sample(186,.4,.65,True)
        c.tick(3,lower,lower,down);c.tick(4.1,lower,lower,down)
        self.assertEqual(c.action,"probe_roll")
        self.assertEqual(c.goal[FL],down[FL])
        self.assertEqual(c.base,down)
        # When already holding for manual measurement, contact loss
        # must never cause automatic pressure movement.
        c.state="manual_measure";c.pending_level={"result":"preferred"}
        c.tick(5,Sample(206,0,0,True),None,down)
        self.assertEqual(c.state,"fault")
        self.assertEqual(c.goal,down)

    def test_highest_never_reengages_stops_after_bounded_descent(self):
        c=self.highest()
        s=Sample(206,0,0,True)
        c.tick(.1,s,s,c.goal)
        for i in range(1,MAX_HIGHEST_BACKOFFS+2):
            before=c.goal
            c.tick(3*i,s,s,c.goal)
            c.tick(3*i+1.1,s,s,c.goal)
            self.assertTrue(all(b<=a for a,b in zip(before,c.goal)))
            if c.state=="fault":break
        self.assertEqual(c.state,"fault")
        self.assertIn("descent limit",c.status)
        self.assertEqual(c.high_backoffs,MAX_HIGHEST_BACKOFFS)

    def test_highest_descent_sensor_fault_and_duplicate_anchor(self):
        for s in (None,Sample(-1,0,0),Sample(190,6,0)):
            c=self.highest()
            c.tick(.1,Sample(206,0,0,True),None,c.goal)
            held=c.goal
            c.tick(.2,s,s,held)
            self.assertEqual(c.state,"fault")
            self.assertEqual(c.goal,held)
        c=self.highest()
        c.tick(.1,Sample(206,0,0,True),None,c.goal)
        s=Sample(136,0,0,True)
        c.tick(1,s,s,c.goal);c.tick(2.1,s,s,c.goal)
        self.assertEqual(c.state,"fault")
        self.assertIn("no distinct upper anchor",c.status)

    def test_discovery_with_sensor_response_lag(self):
        # Simulate rate-limited pressure output and a delayed height/tilt
        # response. No claim about the actual platform's dynamics.
        c=Controller(Settings())
        now=0.;words=ZERO;h=r=p=0.;history=deque(maxlen=41)
        initial=Sample(0,0,0,True)
        c.start("level",now,initial)
        levels=[];first_time=None
        for i in range(14000):
            now+=.05
            target=self.plant(words)
            h+=.05/.6*(target.height-h)
            r+=.05/.6*(target.roll-r)
            p+=.05/.6*(target.pitch-p)
            history.append((h,r,p))
            stable=len(history)==41 and all(max(v)-min(v)<=limit for v,limit in zip(zip(*history),(.2,.05,.05)))
            live=Sample(h,r,p,False)
            avg=Sample(*(sum(v)/len(v) for v in zip(*history)),stable)
            c.tick(now,live,avg,words)
            if c.state=="manual_measure":
                if first_time is None:
                    first_time=now
                    self.assertIsNotNone(c.end_height)
                    self.assertTrue(c.scout_onset[0]>=1)
                    self.assertIsNotNone(c.scout_recontact)
                    self.assertGreaterEqual(c.end_height-c.scout_recontact[0],1)
                levels.append(avg.height)
                c.record_manual(now,live,avg,{"FL":avg.height+6,"FR":avg.height+6,"RC":avg.height+6})
            elif c.state=="next_level" and stable:
                c.continue_levels(now,avg)
            elif c.state=="held":
                break
            self.assertNotEqual(c.state,"fault",c.status)
            words=slew(words,c.goal,c.command_slew*.05)
        else:self.fail("Delayed-response workflow did not finish")
        self.assertEqual(len(levels),4)
        self.assertLess(first_time,200)
        self.assertLess(abs(levels[0]-20),2)
        self.assertEqual(len(c.calibration),4)

    def test_sweep_with_ratios_and_ceiling(self):
        c=Controller(Settings(ceiling=2000,step=250,cycles=2,dwell=1,timeout=10,ratios=(1.2,1,1,1,1,1)))
        c.start("sweep",0,Sample(0,0,0,True))
        e,_=self.drive(c)
        self.assertEqual(c.state,"done",c.status)
        steps=[x for x in e if x["kind"]=="pressure_step"]
        self.assertEqual({x["cycle"] for x in steps},{1,2})
        self.assertEqual({x["direction"] for x in steps},{"up","down"})
        self.assertTrue(all(max(x["sent"])<=2000 for x in steps))
        self.assertEqual(c.goal,ZERO)

    def test_negative_stale_and_settling_timeout(self):
        cfg=Settings(dwell=1,timeout=2)
        for s in (None,Sample(-1,0,0),Sample(0,9,0)):
            c=Controller(cfg);c.manual((100,)*6,0)
            c.tick(.1,s,None,(25,)*6)
            self.assertEqual(c.state,"fault")
            self.assertEqual(c.goal,(25,)*6)
        c=Controller(cfg);c.manual((100,)*6,0)
        s=Sample(5,0,0,False)
        c.tick(1,s,s,(100,)*6);c.tick(4,s,s,(100,)*6)
        self.assertEqual(c.state,"fault")
        self.assertEqual(c.take_events()[0]["kind"],"unsettled")

    def test_mm_stop_does_not_request_another_probe(self):
        c=Controller(Settings(level_spread_tol=1.0))
        c.mode="level";c.level_index=0;c.targets=[20,80,140,190]
        c.goal=c.sent=c.base=(2000,)*6
        c.action="probe_roll";c.state="waiting"
        c.before=Sample(20,.8,.6,True);c.level_start=0
        good=Sample(20,.02,.02,True)
        self.assertLess(c.predicted_level_span(good),1)
        c._level_result(5,good,5)
        self.assertEqual(c.state,"manual_measure")
        self.assertEqual(c.pending_level["result"],"preferred")
        self.assertEqual(c.goal,c.sent)
        self.assertEqual(len(c.jac),0)

    def test_anchor_approach_does_not_chase_nominal_if_already_level(self):
        c=Controller(Settings(level_approach_tol=3,level_spread_tol=1))
        c.mode="level";c.level_index=0;c.targets=[20,80,140,190]
        c.goal=c.sent=(2000,)*6;c.nominal=2000
        s=Sample(16.5,.02,.02,True)
        c._approach_point(10,s,5)
        self.assertEqual(c.state,"manual_measure")
        self.assertEqual(c.pending_level["sample"].height,16.5)
        self.assertEqual(c.goal,c.sent)

    def test_level_spread_quality_legacy_angular_fallback(self):
        c=Controller(Settings(level_spread_tol=1))
        s=Sample(20,.095,.095,True)
        self.assertGreater(c.predicted_level_span(s),1)
        self.assertTrue(c._within(s))  # do not spend more time than v22
        self.assertEqual(c._level_quality(s),"acceptable")
        self.assertEqual(c._level_quality(Sample(20,.3,0,True)),"unsuccessful")

    def test_relaxed_tolerance_and_no_move_on_manual_record(self):
        c=Controller(Settings(preferred_time=10,relaxed_time=10))
        c.mode="level";c.level_index=0;c.targets=[20,80,140,190];c.end_height=205
        c.action="trim";c.goal=c.sent=c.base=(2000,)*6
        c.before=Sample(20,.8,.6,True);c.level_start=0
        s=Sample(20,.15,-.15,True)
        c._level_result(11,s,5)
        self.assertEqual(c.state,"manual_measure")
        self.assertEqual(c.pending_level["result"],"acceptable")
        c.record_manual(12,s,s,{"FR":26.2,"RC":25.8})
        self.assertEqual(c.state,"next_level")
        self.assertEqual(c.goal,(2000,)*6)
        self.assertEqual(c.level_index,0)

    def test_early_contact_range_stops_sweep_inflight(self):
        c=Controller(Settings(dwell=1,timeout=2))
        c.start("sweep",0,Sample(0,0,0,True))
        c.tick(0,Sample(0,0,0,True),Sample(0,0,0,True),ZERO)
        c.tick(1.1,Sample(0,0,0,True),Sample(0,0,0,True),ZERO)
        self.assertEqual(c.goal,(100,)*6)
        s=Sample(201,0,0,True)
        c.tick(1.2,s,s,(50,)*6)
        self.assertEqual(c.goal,(50,)*6)
        c.tick(2.3,s,s,(50,)*6)
        self.assertEqual(c.direction,"down")
        self.assertEqual(c.goal,ZERO)


    def test_fourth_drift_preserves_manual_observation_without_motion(self):
        c=self.highest()
        initial=Sample(193,0,0,True)
        c.tick(1,initial,initial,c.goal)
        c.tick(2.1,initial,initial,c.goal)
        words=c.goal
        moved=Sample(194.5,0,0,True)
        with self.assertRaises(ValueError):
            c.record_manual(10,moved,moved,{"FR":201,"RC":200})
        events=c.take_events()
        self.assertEqual(events[-2]["kind"],"manual_drift")
        self.assertEqual(events[-2]["manual"]["FR"][0],201)
        self.assertEqual(events[-1]["kind"],"fault")
        self.assertFalse(c.qualified)
        self.assertEqual(c.goal,words)
if __name__=="__main__":unittest.main()
