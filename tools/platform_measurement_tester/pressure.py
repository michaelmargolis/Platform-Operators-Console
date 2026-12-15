"""Direct-pressure static commissioning sequences; no sockets or Qt.

Only the ground-loading platform's verified valve order is supported.
Samples are parked-datum lift and verified-reference inclination, not pose.
"""
from dataclasses import dataclass
import math
from .distance import DEFAULT_POINTS, level_span, target_heights, calibration_seed, pressure_slope

N = 6
ZERO = (0,) * N
FL = 5
MAX_MBAR = 6000
# Balanced perturbation patterns, FL held fixed. Actual response/sign is
# identified from settled measurements; no assumption of decoupled axes.
ROLL = (-2/3, -2/3, -2/3, 1, 1, 0)
PITCH = (1, -.25, -.25, -.25, -.25, 0)


@dataclass
class Settings:
    ceiling: int = 6000
    step: int = 100
    cycles: int = 5
    dwell: float = 5
    timeout: float = 45
    low: float = 20
    approx_end: float = 205
    end_band: float = 10
    margin: float = 5
    flat: float = .2
    probe: int = 50
    trim_limit: int = 500
    correction: int = 100
    preferred_time: float = 90
    relaxed_time: float = 60
    tilt_limit: float = 5
    target_roll: float = 0
    target_pitch: float = 0
    payload: float = 0
    plate: float = 6
    seated_contact: float = 0
    slew: float = 300
    distance_low_step: float = 5
    distance_mid_step: float = 10
    distance_high_step: float = 10
    distance_height_tol: float = 1
    distance_level_tol: float = 2
    distance_adjustments: int = 12
    ratios: tuple = (1.,)*N

    def validate(self):
        if not all(math.isfinite(float(v)) for k,v in vars(self).items() if k!="ratios"):
            raise ValueError("Settings must be finite")
        if not (0 < self.ceiling <= MAX_MBAR and 0 < self.step <= self.ceiling and
                1 <= self.cycles <= 50 and 0 < self.dwell <= self.timeout and
                0 < self.low < self.approx_end - self.margin and
                0 < self.margin < self.end_band < self.approx_end and
                0 < self.flat <= .5 and 0 < self.probe <= self.trim_limit and
                0 < self.correction <= self.trim_limit and
                self.preferred_time > 0 and self.relaxed_time > 0 and
                .2 < self.tilt_limit <= 10 and self.payload >= 0 and
                self.plate >= 0 and self.seated_contact >= 0 and 0 < self.slew <= 6000):
            raise ValueError("Invalid pressure, travel, trim or timing settings")
        if not (all(1 <= x <= 50 for x in (self.distance_low_step,self.distance_mid_step,self.distance_high_step))
                and .2 <= self.distance_height_tol <= 2
                and .5 <= self.distance_level_tol <= 3
                and 2 <= self.distance_adjustments <= 30):
            raise ValueError("Invalid distance-sweep settings")
        if len(self.ratios)!=N or any(not math.isfinite(x) or not .1<=x<=3 for x in self.ratios) or self.ratios[FL]!=1:
            raise ValueError("Sweep ratios must be 0.1–3; FL ratio must be 1")


@dataclass(frozen=True)
class Sample:
    height: float
    roll: float
    pitch: float
    stable: bool = False

    def __post_init__(self):
        if not all(math.isfinite(x) for x in (self.height, self.roll, self.pitch)):
            raise ValueError("Non-finite measurement")


def corrected_manual(top, plate=6, seated_contact=0):
    """Report absolute underside-contact height and parked-datum lift."""
    if top is None:
        return None, None
    top = float(top)
    if not math.isfinite(top) or top < plate:
        raise ValueError("Manual top height must be at least the plate thickness")
    return top - plate, top - plate - seated_contact


def interpolate_pressure(points, height):
    """Piecewise linear ascending scout lookup; no extrapolation."""
    pts = []
    for p, h in points:
        if not pts or h > pts[-1][1] + .05:
            pts.append((p, h))
        elif abs(h)<=.5 and abs(pts[-1][1])<=.5:
            # Preserve the upper pressure of the parked deadband so we do
            # not interpolate through a fictitious height rise from p=0.
            pts[-1]=(p,h)
    if len(pts) < 2 or not pts[0][1] <= height <= pts[-1][1]:
        raise ValueError("Height outside measured scout range")
    for (p0,h0),(p1,h1) in zip(pts,pts[1:]):
        if h0 <= height <= h1:
            return int(round(p0 + (p1-p0)*(height-h0)/(h1-h0)))
    raise ValueError("Height not bracketed")


def slew(current, target, step):
    """A single bounded transition in valve words."""
    step=max(1, int(step))
    return tuple(int(a+max(-step,min(step,b-a))) for a,b in zip(current,target))


class Controller:
    """One nonblocking state machine. Advance only with fresh measurement data.

    For each command a caller sends the slew-limited words. A dwell starts
    after those words reach the requested vector; the caller supplies an
    averaged sample with a complete stationary sensor window.
    """
    def __init__(self, settings, points=None):
        settings.validate()
        self.cfg=settings
        self.points=dict(points if points is not None else DEFAULT_POINTS)
        self.calibration=[]
        self.run_id=0
        self.calibration_run=0
        self.calibration_scout=[]
        self.calibration_ceiling=None
        self.calibration_end=None
        self.calibration_reason=""
        self.distance_seed=ZERO
        self.distance_up={}
        self.distance_count=0
        self.distance_started=None
        self.distance_last_settle=0.
        self.distance_before=None
        self.distance_up_count=0
        self.distance_failures=0
        self.distance_seed_source=""
        self.mode="idle"
        self.state="idle"
        self.action=""
        self.goal=ZERO
        self.sent=ZERO
        self.transmit=False
        self.status="Armed — no command sent"
        self.settled_at=None
        self.events=[]
        self.nominal=0
        self.cycle=0
        self.direction=""
        self.scout=[]
        self.flat_count=0
        self.targets=[]
        self.level_index=-1
        self.end_height=None
        self.end_reason=""
        self.contact_ceiling=settings.approx_end-settings.margin
        self.base=ZERO
        self.before=None
        self.jac=[]
        self.probe_from=None
        self.probe_amount=0
        self.level_start=0
        self.tolerance=.1
        self.approach_count=0
        self.pending_level=None
        self.last_sample=None
        self.neg_since=None
        self.sweep_ps=[]
        self.sweep_index=0
        self.qualified=[]
        self.last_level_pressure=0
        self.sweep_limit=False

    def _request(self, words, action, now):
        if len(words)!=N or any(not 0<=v<=self.cfg.ceiling for v in words):
            raise ValueError("Pressure request exceeds verified command range")
        self.goal=tuple(int(round(v)) for v in words)
        self.action=action
        self.state="waiting"
        self.transmit=True
        self.settled_at=None
        self.request_at=now
        self.status=f"{action}: transitioning / settling"
        if self.mode=="distance" and action not in ("distance_seed","distance_return","return"):
            self.distance_count+=1

    def _common(self,p,action,now):
        self.nominal=int(p)
        words=tuple(int(round(self.nominal*x)) for x in self.cfg.ratios) if action=="sweep" else (self.nominal,)*N
        self._request(words,action,now)

    def _event(self, kind, sample, status, now, **extra):
        self.events.append(dict(kind=kind, sample=sample, status=status, now=now,
                                mode=self.mode, action=self.action, cycle=self.cycle,
                                test_run=self.run_id, calibration_run=self.calibration_run if self.mode=="distance" else "",
                                event_state="settled" if kind=="distance_step" else self.state,
                                direction=self.direction, nominal=self.nominal,
                                level=self.level_index+1 if self.level_index>=0 else "",
                                target_mm=0 if self.action in ("return","distance_return","scout_return") else
                                self.targets[self.level_index] if 0<=self.level_index<len(self.targets) else "",
                                end_height=self.end_height, end_reason=self.end_reason,
                                goal=self.goal, sent=self.sent,
                                **extra))

    def take_events(self):
        events,self.events=self.events,[]
        return events

    def hold(self, message="Held by operator", fault=False):
        self.goal=self.sent
        self.state="fault" if fault else "held"
        self.status=message
        self.settled_at=None
        self.pending_level=None
        if fault and self.mode=="distance":
            self.calibration=[];self.calibration_ceiling=None

    def return_floor(self, now, scout=False):
        self.direction="down"
        self.pending_level=None
        self.nominal=0
        self._request(ZERO,"scout_return" if scout else "return",now)

    def manual(self, words, now):
        if self.state not in ("idle","held","done"):
            raise ValueError("Hold the current test before manual pressure control")
        self.run_id+=1
        self.mode="manual"; self.direction=""; self.nominal=words[FL]
        self._request(words,"manual",now)

    def start(self, mode, now, sample):
        if self.state not in ("idle","done") or self.sent!=ZERO:
            raise ValueError("Return to the parked position and confirm it before starting")
        if sample is None or not sample.stable or abs(sample.height)>1:
            raise ValueError("Confirm parked position with fresh, stable zero-datum readings")
        if mode=="distance":
            self._start_distance(now)
            return
        if mode not in ("level","sweep"):
            raise ValueError("Unknown test")
        if mode=="level":
            # Invalidate calibration immediately when a new anchor test starts.
            self.calibration=[]; self.calibration_scout=[]; self.calibration_ceiling=None
            self.calibration_run=0
        self.run_id+=1
        self.mode=mode; self.cycle=1; self.direction="up"
        self.end_height=None; self.end_reason=""; self.scout=[]; self.flat_count=0; self.targets=[]
        self.level_index=-1; self.qualified=[]; self.last_level_pressure=0
        self.contact_ceiling=self.cfg.approx_end-self.cfg.margin
        self.sweep_ps=[]; self.sweep_index=0; self.sweep_limit=False; self.pending_level=None
        self._common(0,"scout" if mode=="level" else "sweep",now)

    def _fail(self, reason, sample, now):
        self._event("fault",sample,reason,now)
        self.hold(reason,True)

    def tick(self, now, live, avg, sent):
        self.sent=tuple(sent)
        self.last_sample=live
        if self.state in ("idle","done","fault"):
            return
        returning=self.state=="waiting" and self.action in ("return","scout_return","distance_return")
        if not returning:
            if live is None:
                self._fail("Sensor data stale/missing — pressure increases suspended",live,now)
                return
            if live.height < -max(.5,self.cfg.flat*2):
                self._fail("Negative lift: check encoder direction and parked datum",live,now)
                return
            self.neg_since=None
            if max(abs(live.roll-self.cfg.target_roll),abs(live.pitch-self.cfg.target_pitch))>self.cfg.tilt_limit:
                self._fail("Inclination exceeds the configured test bound",live,now)
                return
            if self.action=="scout" and live.height>self.cfg.approx_end+self.cfg.end_band:
                self._fail("Encoder exceeds anticipated contact range; verify setup",live,now);return
            if self.mode=="sweep" and self.action=="sweep" and self.direction=="up" and live.height>=self.contact_ceiling and not self.sweep_limit:
                # Freeze the actual in-flight pressure so there is no further
                # increase while the point settles before reversing.
                self.sweep_limit=True
                self.goal=self.sent
                self.nominal=self.sent[FL]
                self.settled_at=None
            if self.mode=="manual" and live.height>=self.contact_ceiling and any(b>a for a,b in zip(self.sent,self.goal)):
                self._fail("Manual move reached contact-range margin",live,now);return
            if self.mode in ("level","distance") and self.action not in ("scout","scout_return","return","distance_return") and self.level_index>=0:
                if live.height >= self.contact_ceiling:
                    self._fail("Contact-range margin reached during levelling",live,now)
                    return
        if self.state!="waiting":
            return
        if self.sent!=self.goal:
            self.settled_at=None
            return
        if self.settled_at is None:
            self.settled_at=now
        elapsed=now-self.settled_at
        if elapsed<self.cfg.dwell:
            return
        # Operator-requested return can finish sending zero without pretending
        # that zero pressure confirms physical parking.
        if self.action=="return":
            self.state="idle"; self.status="Zero pressure commanded — verify the parked position"
            self._event("return",avg,"zero commanded",now)
            return
        if self.action=="distance_return":
            if avg is not None and avg.stable and abs(avg.height)<=1:
                self.state="done"
                self.status=f"Distance sweep complete; {self.distance_failures} outside tolerance. Confirm parked position."
                self._event("return",avg,"zero commanded; parked datum verified by encoder",now)
            elif elapsed>=self.cfg.timeout:
                self._fail("Parked position not confirmed by encoder after distance sweep",live,now)
            return
        if self.action=="scout_return":
            if avg is not None and avg.stable and abs(avg.height)<=1:
                self.state="reseat"; self.status="Scout complete — confirm the parked position, then continue"
                self._event("return",avg,"parked reading; operator confirmation required",now)
            elif elapsed>=self.cfg.timeout:
                self._fail("Return not confirmed by encoder; inspect platform",live,now)
            return
        if avg is None or not avg.stable:
            if elapsed>=self.cfg.timeout:
                self._event("unsettled",avg or live,"settling timeout",now,settle_s=elapsed)
                self.hold("Settling timeout — test suspended; inspect data",True)
            return
        self._settled(now,avg,elapsed)

    def _settled(self, now, s, elapsed):
        a=self.action
        if a=="manual":
            self._event("manual",s,"contact range reached; height unverified" if s.height>=self.contact_ceiling else "settled",now,settle_s=elapsed)
            self.state="held"; self.status="Manual pressures held"
        elif a=="scout":
            self._scout_point(now,s,elapsed)
        elif a=="sweep":
            self._sweep_point(now,s,elapsed)
        elif self.mode=="distance":
            self._distance_settled(now,s,elapsed)
        elif a=="approach":
            self._approach_point(now,s,elapsed)
        elif a in ("probe_roll","probe_pitch","trim"):
            self._level_result(now,s,elapsed)

    def _scout_point(self,now,s,elapsed):
        prev=self.scout[-1] if self.scout else None
        self.scout.append((self.nominal,s.height))
        near=s.height>=self.cfg.approx_end-self.cfg.end_band
        stalled=bool(prev and self.nominal>prev[0] and abs(s.height-prev[1])<=self.cfg.flat)
        # Ignore the parked deadband. A sustained early plateau after real lift
        # is still ambiguous; stop rather than forcing pressure to the ceiling.
        self.flat_count=self.flat_count+1 if stalled and s.height>=self.cfg.low else 0
        flat=stalled and near or self.flat_count>=2
        self._event("scout",s,"possible contact loss / plateau" if flat else "settled",now,settle_s=elapsed)
        if flat or self.nominal>=self.cfg.ceiling:
            self.end_height=s.height
            self.end_reason=("near-end plateau (contact lost or equilibrium)" if near else "early plateau; endpoint not verified") if flat else "pressure ceiling; endpoint not established"
            self.contact_ceiling=s.height-self.cfg.margin
            # Use the highest previously observed distinct point strictly below
            # the contact ceiling; keep room for subsequent pressure trims.
            candidates=[h for p,h in self.scout if h < self.contact_ceiling-.5]
            high=max(candidates,default=0)
            if high<=self.cfg.low+3:
                self._fail("Insufficient measured in-contact range",s,now);return
            self.targets=[self.cfg.low+(high-self.cfg.low)*i/3 for i in range(4)]
            self._event("scout_end",s,self.end_reason,now,highest_test_mm=high)
            self.return_floor(now,scout=True)
        else:
            self._common(min(self.cfg.ceiling,self.nominal+self.cfg.step),"scout",now)

    def continue_levels(self, now, sample):
        if self.state=="reseat":
            if sample is None or not sample.stable or abs(sample.height)>1:
                raise ValueError("Confirm parked position and wait for stationary zero reading")
            self.level_index=0; self.direction="up"
        elif self.state=="next_level":
            if sample is None or not sample.stable:
                raise ValueError("Wait for a fresh stationary reading before continuing")
            self.level_index+=1
        else:
            raise ValueError("No level awaiting confirmation")
        self._begin_level(now)

    def _begin_level(self,now):
        h=self.targets[self.level_index]
        p=interpolate_pressure(self.scout,h)
        self.approach_count=0
        self._common(p,"approach",now)

    def _approach_point(self,now,s,elapsed):
        target=self.targets[self.level_index]
        self._event("approach",s,"settled",now,settle_s=elapsed)
        # Fine pressure steps toward the target, then accept actual settled lift.
        # Moving the other five pressures will change FL lift somewhat.
        err=target-s.height
        if abs(err)>1.0 and self.approach_count<8:
            d=max(1,self.cfg.step//4)
            p=max(0,min(self.cfg.ceiling,self.nominal+(d if err>0 else -d)))
            if p!=self.nominal:
                self.approach_count+=1
                self._common(p,"approach",now)
                return
        if abs(err)>5:
            self._fail("Could not approach nominal height within 5 mm; inspect scout and pressure step",s,now)
            return
        self.base=self.goal
        self.before=s
        self.level_start=now
        self.tolerance=.1
        self.jac=[]
        if self._within(s):
            self._level_done(now,s,"preferred")
        else:
            self._probe(now,s,ROLL,"probe_roll")

    def _within(self,s):
        return max(abs(s.roll-self.cfg.target_roll),abs(s.pitch-self.cfg.target_pitch))<=self.tolerance

    def _allowed(self,words):
        return (all(0<=v<=self.cfg.ceiling and abs(v-b)<=self.cfg.trim_limit
                    for v,b in zip(words,self.base)) and words[FL]==self.base[FL]
                and (self.mode!="distance" or self._distance_allowed(words)))

    def _probe(self,now,s,pattern,action):
        for d in (self.cfg.probe,-self.cfg.probe):
            words=tuple(int(round(x+d*v)) for x,v in zip(self.goal,pattern))
            if self._allowed(words) and words!=self.goal:
                self.probe_from=s; self.probe_amount=d
                self._request(words,action,now)
                return
        self._level_unavailable(now,s,"No feasible bounded probe")

    def _level_unavailable(self,now,s,reason):
        if self.mode=="distance":
            self._distance_finish(now,s,reason)
            return
        self.tolerance=.2
        self._level_done(now,s,"acceptable" if self._within(s) else "unsuccessful",reason)

    def _level_result(self,now,s,elapsed):
        self._event("trim",s,"settled",now,settle_s=elapsed)
        dt=now-self.level_start
        if dt>=self.cfg.preferred_time:
            self.tolerance=.2
        if self._within(s):
            self._level_done(now,s,"preferred" if max(abs(s.roll-self.cfg.target_roll),
                                                       abs(s.pitch-self.cfg.target_pitch))<=.1 else "acceptable")
            return
        if dt>=self.cfg.preferred_time+self.cfg.relaxed_time:
            self._level_done(now,s,"unsuccessful","levelling timeout")
            return
        if self.action in ("probe_roll","probe_pitch"):
            old=self.probe_from
            self.jac.append(((s.roll-old.roll)/self.probe_amount,
                             (s.pitch-old.pitch)/self.probe_amount))
            if self.action=="probe_roll":
                self._probe(now,s,PITCH,"probe_pitch");return
        self._correct(now,s)

    def _correct(self,now,s):
        if len(self.jac)!=2:
            self._level_unavailable(now,s,"Trim response not identified");return
        (a,c),(b,d)=self.jac
        det=a*d-b*c
        norm=math.hypot(a,c)*math.hypot(b,d)
        if norm<1e-8 or abs(det)<.1*norm:
            self._level_unavailable(now,s,"Weak/coupled trim response");return
        r=self.cfg.target_roll-s.roll
        p=self.cfg.target_pitch-s.pitch
        u=(r*d-b*p)/det
        v=(a*p-r*c)/det
        delta=[u*x+v*y for x,y in zip(ROLL,PITCH)]
        peak=max(abs(x) for x in delta)
        scale=min(.8,self.cfg.correction/max(peak,1e-9))
        for _ in range(10):
            words=tuple(int(round(x+scale*y)) for x,y in zip(self.goal,delta))
            if self._allowed(words) and words!=self.goal:
                self._request(words,"trim",now); return
            scale*=.5
        self._level_unavailable(now,s,"Pressure or trim limit reached")

    def _level_done(self,now,s,result,reason=""):
        self.pending_level=dict(sample=s,result=result,reason=reason,initial=self.before,
                                initial_words=self.base,final_words=self.goal,elapsed=now-self.level_start)
        self.state="manual_measure"; self.status=f"Level {self.level_index+1}/4: {result}. Enter manual top heights."
        self._event("level_result",s,result+((": "+reason) if reason else ""),now,
                    initial=self.before,initial_words=self.base,level_s=now-self.level_start)

    def record_manual(self,now,live,avg,manual_top,skip=False):
        if self.state!="manual_measure" or self.pending_level is None:
            raise ValueError("No level result awaiting manual readings")
        if live is None or avg is None or not avg.stable:
            raise ValueError("Wait for fresh stable measurement before recording")
        # Don't claim that old angles/height remained valid while measuring.
        original=self.pending_level
        if max(abs(avg.roll-original["sample"].roll),abs(avg.pitch-original["sample"].pitch))>.05 or abs(avg.height-original["sample"].height)>.2:
            original["sample"]=avg
            error=max(abs(avg.roll-self.cfg.target_roll),abs(avg.pitch-self.cfg.target_pitch))
            original["result"]="preferred" if error<=.1 else "acceptable" if error<=.2 else "unsuccessful"
            self.status="Settled pose changed. Recheck manual readings before recording."
            raise ValueError("Settled pose changed. Recheck manual heights at current pose and record again")
        if not skip and (manual_top.get("FR") is None or manual_top.get("RC") is None):
            raise ValueError("Enter front-right and rear-centre top heights, or explicitly skip")
        manual={}
        for pt in ("FL","FR","RC"):
            top=manual_top.get(pt)
            absolute,lift=corrected_manual(top,self.cfg.plate,self.cfg.seated_contact)
            manual[pt]=(top,absolute,lift)
        self._event("level",avg,original["result"]+(" (manual skipped)" if skip else ""),now,
                    initial=original["initial"],initial_words=original["initial_words"],
                    level_s=original["elapsed"],manual=manual,reason=original["reason"])
        if original["result"] in ("preferred","acceptable") and 0 < avg.height < self.contact_ceiling:
            self.qualified.append((avg.height,tuple(self.sent)))
        self.pending_level=None
        if self.level_index==3:
            # A completed four-point test is the only source of seeds.
            qualified=sorted(self.qualified)
            if len(qualified)>=2 and all(b[0]>a[0]+.5 for a,b in zip(qualified,qualified[1:])):
                self.calibration=qualified
                self.calibration_run=self.run_id
                self.calibration_scout=list(self.scout)
                self.calibration_ceiling=self.contact_ceiling
                self.calibration_end=self.end_height
                self.calibration_reason=self.end_reason
            self.state="held";self.status=f"Four levels recorded; {len(self.calibration)} qualified anchors. Return to parked position."
        else:
            self.state="next_level"
            self.status=f"Level {self.level_index+1}/4 recorded. Confirm clear before next height."


    def predicted_level_span(self,s):
        return level_span(s.roll,s.pitch,self.points,self.cfg.target_roll,self.cfg.target_pitch)

    def _start_distance(self,now):
        if len(self.calibration)<2 or self.calibration_ceiling is None:
            raise ValueError("Complete a qualified four-point levelling test in this armed session first")
        high=min(self.calibration[-1][0],self.calibration_ceiling-1.)
        up=target_heights(high,self.cfg.distance_low_step,self.cfg.distance_mid_step,self.cfg.distance_high_step)
        self.run_id+=1
        self.mode="distance";self.cycle=1
        self.targets=up+list(reversed(up[:-1]))
        self.distance_up_count=len(up)
        self.distance_up={}
        self.distance_failures=0
        self.contact_ceiling=self.calibration_ceiling
        self.end_height=self.calibration_end
        self.end_reason=self.calibration_reason
        self.level_index=0
        self.pending_level=None
        self._begin_distance(now)

    def _begin_distance(self,now):
        h=self.targets[self.level_index]
        self.direction="up" if self.level_index<self.distance_up_count else "down"
        self.distance_seed_source="four-point / scout interpolation"
        words=calibration_seed(self.calibration,self.calibration_scout,h,interpolate_pressure,self.cfg.ceiling)
        if self.direction=="down" and h in self.distance_up:
            words=self.distance_up[h]
            self.distance_seed_source="ascending distance point"
        self.distance_seed=tuple(words)
        self.base=self.distance_seed
        self.nominal=words[FL]
        self.distance_count=0
        self.distance_started=None
        self.distance_last_settle=0.
        self.distance_before=None
        self.jac=[]
        self._request(words,"distance_seed",now)

    def _distance_allowed(self,words):
        return all(0<=v<=self.cfg.ceiling and abs(v-b)<=self.cfg.trim_limit
                   for v,b in zip(words,self.distance_seed))

    def _distance_settled(self,now,s,elapsed):
        self.distance_last_settle=elapsed
        if self.distance_started is None:
            self.distance_started=now
            self.distance_before=s
        target=self.targets[self.level_index]
        err=target-s.height
        span=self.predicted_level_span(s)
        self._event("distance_adjust",s,"settled",now,settle_s=elapsed,
                    distance_seed=self.distance_seed,distance_seed_source=self.distance_seed_source,
                    distance_adjustments=self.distance_count,height_error_mm=s.height-target,level_span_mm=span,
                    initial=self.distance_before,initial_words=self.distance_seed)
        if abs(err)<=self.cfg.distance_height_tol and span<=self.cfg.distance_level_tol:
            self._distance_finish(now,s)
            return
        if (self.distance_count>=self.cfg.distance_adjustments or
                now-self.distance_started>=self.cfg.preferred_time+self.cfg.relaxed_time):
            self._distance_finish(now,s,"distance adjustment limit reached")
            return
        # Complete the two local probe measurements before using their Jacobian.
        if self.action in ("probe_roll","probe_pitch"):
            old=self.probe_from
            self.jac.append(((s.roll-old.roll)/self.probe_amount,
                             (s.pitch-old.pitch)/self.probe_amount))
            if self.action=="probe_roll":
                self._probe(now,s,PITCH,"probe_pitch");return
        # Re-correct lift after inclination trims. Change all six by the same
        # bounded increment, keeping the learned differential offsets.
        if abs(err)>self.cfg.distance_height_tol:
            slope=pressure_slope(self.calibration,self.calibration_scout,target,
                                 interpolate_pressure,self.cfg.ceiling)
            d=int(round(max(-self.cfg.correction,min(self.cfg.correction,.8*err*slope))))
            if d==0:d=1 if err>0 else -1
            for _ in range(10):
                words=tuple(v+d for v in self.goal)
                if d and self._distance_allowed(words):
                    self.nominal=words[FL]
                    self.jac=[]
                    self._request(words,"distance_height",now);return
                d=int(d/2)
            self._distance_finish(now,s,"height correction bound reached")
            return
        # A good seed needs no probes. Re-use the existing two-axis trim
        # routine only when feedback shows the platform is not level.
        if span>self.cfg.distance_level_tol:
            if len(self.jac)==2:
                self._correct(now,s)
            else:
                self.base=self.goal
                self.jac=[]
                self._probe(now,s,ROLL,"probe_roll")
            return
        self._distance_finish(now,s)

    def _distance_finish(self,now,s,reason=""):
        h=self.targets[self.level_index]
        err=s.height-h
        span=self.predicted_level_span(s)
        within=abs(err)<=self.cfg.distance_height_tol and span<=self.cfg.distance_level_tol
        acceptable=abs(err)<=2 and span<=self.cfg.distance_level_tol
        # Preserve usable near-misses, explicitly flag them, but stop on
        # larger errors rather than silently continuing a failed calibration.
        status="preferred" if within else "acceptable" if acceptable else "outside tolerance"
        if not (within or acceptable):self.distance_failures+=1
        self._event("distance_step",s,status,now,
                    reason=reason,level_s=now-self.distance_started,settle_s=self.distance_last_settle,
                    initial=self.distance_before,initial_words=self.distance_seed,
                    distance_seed=self.distance_seed,distance_seed_source=self.distance_seed_source,
                    distance_adjustments=self.distance_count,height_error_mm=err,level_span_mm=span)
        if abs(err)>5 or span>5 or max(abs(s.roll-self.cfg.target_roll),abs(s.pitch-self.cfg.target_pitch))>.2:
            self._fail("Distance point outside relaxed height/level bounds; inspect recorded point",s,now)
            return
        if self.direction=="up" and (within or acceptable):
            self.distance_up[h]=tuple(self.sent)
        if self.level_index+1>=len(self.targets):
            self.nominal=0
            self._request(ZERO,"distance_return",now)
        else:
            self.level_index+=1
            self._begin_distance(now)

    def _sweep_point(self,now,s,elapsed):
        limit=self.sweep_limit or s.height>=self.contact_ceiling
        pmax=int(self.cfg.ceiling/max(self.cfg.ratios))
        self._event("pressure_step",s,"contact range reached" if limit else "settled",now,settle_s=elapsed)
        if self.direction=="up":
            self.sweep_ps.append(self.nominal)
            if limit or self.nominal>=pmax:
                self.direction="down";self.sweep_limit=False;self.sweep_index=len(self.sweep_ps)-2
                if self.sweep_index<0:
                    self._fail("No usable sweep range",s,now);return
                self._common(self.sweep_ps[self.sweep_index],"sweep",now)
            else:
                self._common(min(pmax,self.nominal+self.cfg.step),"sweep",now)
        else:
            if self.sweep_index<=0:
                if self.cycle>=self.cfg.cycles:
                    self.state="done";self.status="Sweep complete — zero pressure commanded; verify parked position"
                else:
                    if abs(s.height)>1:
                        self._fail("Not at parked position before next cycle",s,now);return
                    self.cycle+=1;self.direction="up";self.sweep_ps=[0];self.sweep_limit=False
                    self._common(min(pmax,self.cfg.step),"sweep",now)
            else:
                self.sweep_index-=1
                self._common(self.sweep_ps[self.sweep_index],"sweep",now)
