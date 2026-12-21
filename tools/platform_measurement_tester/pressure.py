"""Direct-pressure static commissioning sequences; no sockets or Qt.

Only the ground-loading platform's verified valve order is supported.
Samples are parked-datum lift and verified-reference inclination, not pose.
"""
from dataclasses import dataclass
from collections import deque
import math
from .distance import DEFAULT_POINTS, level_span, target_heights, calibration_seed, pressure_slope

N = 6
ZERO = (0,) * N
FL = 5
MAX_MBAR = 6000
MAX_HIGHEST_BACKOFFS = 12
# Travel/approach separation: these are braking bands, not physical limits.
TRAVEL_PRESSURE_BAND = 300  # mbar remaining to a calibrated target
TRAVEL_HEIGHT_BAND = 15  # mm remaining to a calibrated target
PARK_SLOW_HEIGHT = 30  # mm
SCOUT_PLATEAU_WINDOW = 1.25  # seconds, longer than sensor freshness allowance
SCOUT_PLATEAU_PRESSURE = 50  # mbar minimum actual change during plateau window
SCOUT_PEAK_OBSERVE = 1.5  # seconds at held peak, not full settling
SCOUT_RECONTACT_DROP = 1.0  # mm below observed peak
SCOUT_RECONTACT_CONFIRM = .25  # seconds of continued lower readings
SCOUT_DESCENT_LIMIT = 2000  # mbar maximum blind downward search
SCOUT_TOP_SLOW_BAND = 30  # mm below expected encoder end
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
    level_spread_tol: float = 1.0  # preferred max-min estimated spread (mm)
    level_approach_tol: float = 3.0  # anchor height is measured, not commanded
    preferred_time: float = 90
    relaxed_time: float = 60
    tilt_limit: float = 5
    target_roll: float = 0
    target_pitch: float = 0
    payload: float = 0
    plate: float = 6
    seated_contact: float = 0
    slew: float = 300
    discovery_slew: float = 100
    travel_slew: float = 900
    distance_start: float = 10
    distance_end: float = 0  # automatic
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
                .5 <= self.level_spread_tol <= 3 and 1 <= self.level_approach_tol <= 5 and
                .2 < self.tilt_limit <= 10 and self.payload >= 0 and
                self.plate >= 0 and self.seated_contact >= 0 and 0 < self.slew <= 6000 and
                20 <= self.discovery_slew <= 6000 and 50 <= self.travel_slew <= 6000):
            raise ValueError("Invalid pressure, travel, trim or timing settings")
        if not (10<=self.distance_start<=350 and (self.distance_end==0 or self.distance_start<=self.distance_end<=350)):
            raise ValueError("Invalid distance start/end")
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
    heights: tuple = ()  # optional exact FL, FR, RC estimates from synchronized sensors

    def __post_init__(self):
        if not all(math.isfinite(x) for x in (self.height, self.roll, self.pitch)):
            raise ValueError("Non-finite measurement")
        if self.heights and (len(self.heights)!=3 or not all(math.isfinite(x) for x in self.heights)):
            raise ValueError("Invalid three-point lift estimates")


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
        self.seed_points=[]
        self.calibration=[]
        self.run_id=0
        self.calibration_run=0; self.calibration_source=""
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
        self.level_offsets=ZERO
        self.scout_phase=""
        self.scout_onset=None
        self.scout_trace=deque()
        self.scout_peak_sample=None
        self.scout_peak_p=0
        self.scout_stop_pressure=0
        self.scout_stop_reason=""
        self.scout_plateau_seen=False
        self.scout_recontact_since=None
        self.scout_recontact=None
        self.approach_previous=None
        self.high_backoffs=0
        self.last_level_height=None
        self.sweep_limit=False
        self.range_result=None
        self.dtop_plan=None
        self.dtop_results=[]
        self.dtop_failures=0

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

    def _pressure_bounds(self):
        return max(0,-min(self.level_offsets)), min(self.cfg.ceiling,self.cfg.ceiling-max(self.level_offsets))

    def _level_pressure(self,p,action,now):
        lo,hi=self._pressure_bounds()
        self.nominal=max(lo,min(hi,int(round(p))))
        self._request(tuple(self.nominal+d for d in self.level_offsets),action,now)

    @property
    def command_slew(self):
        """Separate long travel from the existing bounded fine corrections."""
        fine=self.cfg.slew
        discovery=min(fine,self.cfg.discovery_slew)
        travel=max(fine,self.cfg.travel_slew)
        s=self.last_sample
        # No high-rate travel when measurements are unavailable or suspect.
        valid=(s is not None and s.height>=0 and
               max(abs(s.roll-self.cfg.target_roll),abs(s.pitch-self.cfg.target_pitch))<=self.cfg.tilt_limit and
               s.height<=self.cfg.approx_end+self.cfg.end_band)
        if self.action in ("scout_ramp","scout_peak","scout_descent"):
            if (self.state=="waiting" and valid and self.action=="scout_ramp" and
                    self.scout_phase=="high" and
                    max(30.,self.cfg.low)<=s.height<self.cfg.approx_end-max(SCOUT_TOP_SLOW_BAND,self.cfg.end_band)):
                return travel
            return discovery
        if self.state=="waiting" and valid:
            if self.action in ("return","distance_return","range_return","scout_return","dtop_return"):
                if s.height>PARK_SLOW_HEIGHT and min(self.sent)>TRAVEL_PRESSURE_BAND:
                    return travel
            if self.action in ("level_travel","high_seek") and 0<=self.level_index<len(self.targets):
                remaining=max(abs(b-a) for a,b in zip(self.sent,self.goal))
                if remaining>TRAVEL_PRESSURE_BAND and abs(self.targets[self.level_index]-s.height)>TRAVEL_HEIGHT_BAND:
                    return travel
        return fine

    def _event(self, kind, sample, status, now, **extra):
        if self.mode=="dtop" and self.dtop_plan is not None:
            point=self.dtop_plan.points[self.level_index] if 0<=self.level_index<len(self.dtop_plan.points) else None
            extra.update(dtop_file=self.dtop_plan.table.name,dtop_sha256=self.dtop_plan.table.sha256,
                         dtop_geometry=self.dtop_plan.geometry,dtop_tare_kg=40.,
                         dtop_equivalent_load_kg=self.dtop_plan.equivalent_load,
                         dtop_stop_height_mm=self.dtop_plan.stop_height,
                         dtop_branch=point.direction if point and self.action=="dtop_point" else "",
                         dtop_compressions=point.compressions if point and self.action=="dtop_point" else ())
        self.events.append(dict(kind=kind, sample=sample, status=status, now=now,
                                mode=self.mode, action=self.action, cycle=self.cycle,
                                test_run=self.run_id, calibration_run=self.calibration_run if self.mode=="distance" else "",
                                calibration_source=self.calibration_source if self.mode=="distance" else "",
                                event_state="settled" if kind in ("distance_step","dtop_step") else self.state,
                                direction=self.direction, nominal=self.nominal,
                                level=self.level_index+1 if self.level_index>=0 else "",
                                target_mm=0 if self.action in ("return","distance_return","range_return","scout_return","dtop_return") else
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
            self.seed_points=[]
            self.calibration=[];self.calibration_ceiling=None

    def return_floor(self, now):
        self.direction="down"
        self.pending_level=None
        self.nominal=0
        self._request(ZERO,"return",now)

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
        if mode not in ("level","sweep","range"):
            raise ValueError("Unknown test")
        if mode=="level":
            # Invalidate calibration immediately when a new anchor test starts.
            self.seed_points=[]
            self.calibration=[]; self.calibration_scout=[]; self.calibration_ceiling=None
            self.calibration_run=0; self.calibration_source=""
        self.run_id+=1
        self.mode=mode; self.cycle=1; self.direction="up"
        self.end_height=None; self.end_reason=""; self.scout=[]; self.flat_count=0; self.targets=[]
        self.level_index=-1; self.qualified=[]; self.level_offsets=ZERO
        self.high_backoffs=0; self.last_level_height=None
        self.contact_ceiling=self.cfg.approx_end-self.cfg.margin
        self.sweep_ps=[]; self.sweep_index=0; self.sweep_limit=False; self.pending_level=None
        self.last_sample=sample
        if mode in ("level","range"):
            # Shared equal-pressure scan, starting from parked. No anchor
            # or differential trim is used during discovery.
            self.low_scout=[]
            self.scout_phase="onset"
            self.scout=[(0,0.)]
            self.scout_onset=None
            self.scout_trace=deque()
            self.scout_peak_sample=None
            self.scout_peak_p=0
            self.scout_stop_pressure=0
            self.scout_stop_reason=""
            self.scout_plateau_seen=False
            self.scout_recontact_since=None
            self.scout_recontact=None
            self.range_result=None
            self.nominal=0
            self._next_scout(now)
        else:
            self._common(0,"sweep",now)

    def start_dtop(self, plan, now, sample):
        """Direct branch validation; no four-point data, trims or hidden corrections."""
        if self.state not in ("idle","done") or self.sent!=ZERO:
            raise ValueError("Return to parked position before starting")
        if sample is None or not sample.stable or abs(sample.height)>1:
            raise ValueError("Confirm parked position with fresh, stable zero-datum readings")
        if max(abs(sample.roll-self.cfg.target_roll),abs(sample.pitch-self.cfg.target_pitch))>self.cfg.tilt_limit:
            raise ValueError("Parked inclination exceeds test bound")
        if plan.payload!=self.cfg.payload or plan.ceiling!=self.cfg.ceiling:
            raise ValueError("Payload or pressure ceiling changed; preview again")
        if not plan.points or not 0<plan.stop_height<=plan.contact_ceiling<=self.cfg.approx_end-self.cfg.margin:
            raise ValueError("Invalid validation range")
        if any(not 0<p.height<plan.stop_height or len(p.words)!=N or
               any(not 0<=v<self.cfg.ceiling for v in p.words) for p in plan.points):
            raise ValueError("Invalid validation target or pressure")
        self.run_id+=1
        self.mode="dtop"; self.cycle=1
        self.dtop_plan=plan;self.dtop_results=[];self.dtop_failures=0
        self.targets=[p.height for p in plan.points]
        self.contact_ceiling=plan.contact_ceiling
        self.end_height=None;self.end_reason=""
        self.level_index=0;self.pending_level=None;self.last_sample=sample
        self._begin_dtop(now)

    def _begin_dtop(self,now):
        point=self.dtop_plan.points[self.level_index]
        self.direction=point.direction
        self.nominal=point.words[FL]
        self._request(point.words,"dtop_point",now)

    def _dtop_settled(self,now,s,elapsed):
        point=self.dtop_plan.points[self.level_index]
        from .measurement import axis_mapping, gravity_up, predict
        mapping=axis_mapping("X,Y,Z")
        heights=predict(s.height,"FL",self.points,gravity_up((s.roll,s.pitch,0),mapping),
                        gravity_up((0.,0.,0.),mapping))
        fl,fr,rc=s.heights or tuple(heights[k] for k in ("FL","FR","RC"))
        mean=(fl+fr+rc)/3
        spread=max(fl,fr,rc)-min(fl,fr,rc)
        err=mean-point.height
        ok=abs(err)<=self.cfg.distance_height_tol and spread<=self.cfg.distance_level_tol
        if not ok:self.dtop_failures+=1
        result=dict(target=point.height,direction=point.direction,fl=fl,fr=fr,rc=rc,
                    mean=mean,error=err,spread=spread,status="within tolerance" if ok else "outside tolerance")
        self.dtop_results.append(result)
        self._event("dtop_step",s,result["status"],now,settle_s=elapsed,
                    dtop_mean_height_mm=mean,dtop_mean_error_mm=err,dtop_min_height_mm=min(fl,fr,rc),
                    dtop_fl_mm=fl,dtop_fr_mm=fr,dtop_rc_mm=rc,dtop_spread_mm=spread,
                    height_error_mm=s.height-point.height)
        # A tracking miss is the result, not an automatic correction or fault.
        if self.level_index+1==len(self.targets):
            self.nominal=0; self._request(ZERO,"dtop_return",now)
        else:
            self.level_index+=1;self._begin_dtop(now)

    def _fail(self, reason, sample, now):
        self._event("fault",sample,reason,now)
        self.hold(reason,True)

    def tick(self, now, live, avg, sent):
        self.sent=tuple(sent)
        self.last_sample=live
        if self.state in ("idle","done","fault"):
            return
        returning=self.state=="waiting" and self.action in ("return","distance_return","range_return","scout_return","dtop_return")
        if not returning:
            if live is None:
                self._fail("Sensor data stale/missing — pressure increases suspended",live,now)
                return
            if live.height < -max(.5,self.cfg.flat*2):
                self._fail("Negative lift: check encoder direction and parked datum",live,now)
                return
            self.neg_since=None
            if self.mode=="dtop" and live.height>=min(self.contact_ceiling,self.dtop_plan.stop_height):
                self._fail("D-to-P actual-lift stop/contact margin reached — inspect and save",live,now)
                return
            if max(abs(live.roll-self.cfg.target_roll),abs(live.pitch-self.cfg.target_pitch))>self.cfg.tilt_limit:
                self._fail("Inclination exceeds the configured test bound",live,now)
                return
            if self.action in ("scout_ramp","scout_peak","scout_descent") and live.height>self.cfg.approx_end+self.cfg.end_band:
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
            if self.mode=="level" and self.scout_phase=="onset" and self.action=="scout_ramp" and live.height>=self.contact_ceiling:
                self._fail("Contact-range margin reached during low-height discovery",live,now);return
            if self._highest_active() and self.action not in ("return","distance_return"):
                if live.height>self.cfg.approx_end+self.cfg.end_band:
                    self._fail("Encoder exceeds anticipated contact range; verify setup",live,now);return
                if live.height>=self.contact_ceiling and self.action!="high_backoff":
                    # Cancel any ongoing seek or tilt probe, reducing from
                    # the last transmitted vector, not the unachieved goal.
                    self._high_backoff(now,live,"Contact margin reached");return
                if self.action=="high_backoff" and any(b>a for a,b in zip(self.sent,self.goal)):
                    self._fail("Highest-point recovery would increase a valve pressure",live,now);return
                if self.action=="high_seek" and live.height>=self.targets[3] and any(b>a for a,b in zip(self.sent,self.goal)):
                    self.nominal=self.sent[FL]
                    self._request(self.sent,"high_seek",now)
                    self.status="Level 4/4: target reached — settling"
            elif self.mode in ("level","distance") and self.action not in ("scout_ramp","scout_peak","scout_descent","return","distance_return","scout_return") and self.level_index>=0:
                # After endpoint discovery the encoder may be disengaged.
                # Only allow a non-increasing vector until verified recontact.
                descending_recontact=(self.action=="reacquire" and self.state=="waiting" and
                                      all(b<=a for a,b in zip(self.sent,self.goal)))
                if live.height>=self.contact_ceiling and not descending_recontact:
                    self._fail("Contact-range margin reached during levelling",live,now)
                    return
            if (self.mode=="level" and self.action=="level_travel" and
                    live.height>=self.targets[self.level_index] and
                    any(b>a for a,b in zip(self.sent,self.goal))):
                self.nominal=self.sent[FL]
                self._request(self.sent,"approach",now)
                self.status=f"Level {self.level_index+1}/4: target reached — settling"
        if self.state!="waiting":
            return
        if self.action=="scout_ramp":
            self._ramp_tick(now,live)
            return
        if self.action=="scout_peak":
            self._peak_tick(now,live)
            return
        if self.action=="scout_descent":
            self._descent_tick(now,live)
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
        if self.action in ("distance_return","range_return","scout_return","dtop_return"):
            if self.action=="scout_return":
                if (live is not None and avg is not None and avg.stable and abs(avg.height)<=1 and
                        abs(live.height)<=1 and max(abs(live.roll-self.cfg.target_roll),abs(live.pitch-self.cfg.target_pitch))<=self.cfg.tilt_limit):
                    self._event("scout_parked",avg,"parked datum verified; starting level 1",now)
                    self.level_index=0;self.direction="up"
                    self._begin_level(now)
                elif elapsed>=self.cfg.timeout:
                    self._fail("Parked position not confirmed after discovery; inspect before calibrating",live,now)
                return
            range_check=self.action=="range_return"
            if avg is not None and avg.stable and abs(avg.height)<=1:
                self.state="done"
                self.status=("Range check complete — "+self.end_reason+". Confirm parked position." if range_check else
                             f"D-to-P validation complete; {self.dtop_failures}/{len(self.dtop_results)} outside tolerance. Confirm parked position." if self.action=="dtop_return" else
                             f"Distance sweep complete; {self.distance_failures} outside tolerance. Confirm parked position.")
                self._event("return",avg,"zero commanded; parked datum verified by encoder",now)
            elif elapsed>=self.cfg.timeout:
                self._fail("Parked position not confirmed by encoder after "+("range check" if range_check else "D-to-P validation" if self.action=="dtop_return" else "distance sweep"),live,now)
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
        elif a=="sweep":
            self._sweep_point(now,s,elapsed)
        elif self.mode=="dtop" and a=="dtop_point":
            self._dtop_settled(now,s,elapsed)
        elif self.mode=="distance":
            self._distance_settled(now,s,elapsed)
        elif a in ("high_seek","high_backoff"):
            self._highest_settled(now,s,elapsed)
        elif a=="reacquire":
            self._event("reacquire",s,"contact not verified" if s.height>=self.contact_ceiling else "settled inside contact margin",now,settle_s=elapsed)
            if s.height>=self.contact_ceiling:
                self._fail("Encoder did not return inside contact margin after endpoint discovery",s,now)
                return
            self.action="approach"
            self._approach_point(now,s,elapsed)
        elif a in ("approach","level_travel"):
            self._approach_point(now,s,elapsed)
        elif a in ("probe_roll","probe_pitch","trim"):
            if self._highest_active() and s.height>self._highest_upper():
                self._high_backoff(now,s,"Settled trim raised highest point above its upper target")
            else:
                self._level_result(now,s,elapsed)

    def _next_scout(self,now):
        self._level_pressure(self.nominal+self.cfg.step,"scout_ramp",now)
        self.status=("Discovering 1 mm lift onset — continuous ramp" if self.scout_phase=="onset"
                     else "Discovering upper range — continuous ascent")

    def _observe_peak(self,s):
        if self.scout_peak_sample is None or s.height>self.scout_peak_sample.height:
            self.scout_peak_sample=Sample(s.height,s.roll,s.pitch,False)
            self.scout_peak_p=self.sent[FL]

    def _trace_flat(self,now,s,direction):
        """Short rolling encoder span, with actual pressure movement.

        A plateau candidate is not a proof of contact loss. Initial parked
        deadband is excluded, and no further increase follows detection.
        """
        self.scout_trace.append((now,self.sent[FL],s.height))
        while len(self.scout_trace)>1 and self.scout_trace[1][0]<=now-SCOUT_PLATEAU_WINDOW:
            self.scout_trace.popleft()
        t,p,_=self.scout_trace[0]
        if now-t<SCOUT_PLATEAU_WINDOW-1e-6 or not self.scout_onset:return False
        hs=[x[2] for x in self.scout_trace]
        return ((self.sent[FL]-p)*direction>=SCOUT_PLATEAU_PRESSURE and
                min(hs)>=.5 and max(hs)-min(hs)<=self.cfg.flat)

    def _ramp_tick(self,now,s):
        self._observe_peak(s)
        if self.scout_onset is None and s.height>=1.:
            self.scout_onset=(s.height,self.sent[FL])
            self.scout_phase="high"
            self.scout_trace.clear()
            self._event("scout_onset",Sample(s.height,s.roll,s.pitch,False),
                        "first observed lift >= 1 mm; provisional",now)
        flat=self._trace_flat(now,s,1)
        p=self.sent[FL]
        limit=p>=self._pressure_bounds()[1]
        # No dwell at any ramp increment. Log observed pressure/height
        # pairs at the configured step and at the in-flight stopping vector.
        if (self.sent==self.goal or flat or limit) and p>self.scout[-1][0]:
            self.scout.append((p,s.height))
            self._event("scout_ramp",Sample(s.height,s.roll,s.pitch,False),"moving; provisional",now)
        if flat or limit:
            self.scout_stop_pressure=p
            self.scout_stop_reason="pressure ceiling" if limit else "plateau candidate"
            self.scout_plateau_seen=flat
            self.nominal=p
            self._request(self.sent,"scout_peak",now)
            self.scout_trace.clear()
            self.status=f"{self.scout_stop_reason} — brief peak observation"
        elif self.sent==self.goal:
            self.nominal=p
            self._next_scout(now)

    def _peak_tick(self,now,s):
        self._observe_peak(s)
        # A brief observation lets residual motion appear without requiring
        # the 5–45 s stationary-position settling criterion.
        self.scout_trace.append((now,self.sent[FL],s.height))
        if now-self.request_at<SCOUT_PEAK_OBSERVE:return
        hs=[x[2] for x in self.scout_trace if x[0]>=now-SCOUT_PLATEAU_WINDOW]
        if len(hs)>=2 and min(hs)>=1 and max(hs)-min(hs)<=self.cfg.flat:
            self.scout_plateau_seen=True
        self._event("scout_peak",Sample(s.height,s.roll,s.pitch,False),
                    self.scout_stop_reason+"; brief observation, not a settled anchor",now)
        # No lift within the pressure ceiling: there is no recontact
        # motion to search for. Report the limited range rather than claim
        # contact loss.
        if self.scout_peak_sample.height<1:
            self._finish_discovery(now,s)
            return
        # A lift appearing only during the brief hold is still provisional.
        if self.scout_onset is None:
            self.scout_onset=(s.height,self.sent[FL])
            self._event("scout_onset",Sample(s.height,s.roll,s.pitch,False),
                        "first lift observed at held peak; provisional",now)
        self.direction="down"
        self.scout_trace.clear()
        self.scout_recontact_since=None
        self._common(max(0,self.scout_stop_pressure-SCOUT_DESCENT_LIMIT),"scout_descent",now)
        self.status="Slow descent — checking encoder resumes movement"

    def _descent_tick(self,now,s):
        # The downward search never requests a pressure increase.
        if any(b>a for a,b in zip(self.sent,self.goal)):
            self._fail("Discovery descent requested a pressure increase",s,now);return
        self._observe_peak(s)
        if self._trace_flat(now,s,-1):self.scout_plateau_seen=True
        drop=self.scout_peak_sample.height-s.height
        if drop>=max(SCOUT_RECONTACT_DROP,3*self.cfg.flat):
            if self.scout_recontact_since is None:self.scout_recontact_since=now
            if now-self.scout_recontact_since>=SCOUT_RECONTACT_CONFIRM:
                self.scout_recontact=(s.height,self.sent[FL])
                self._event("scout_recontact",Sample(s.height,s.roll,s.pitch,False),
                            "encoder responded during descent; provisional",now)
                self._finish_discovery(now,s)
                return
        else:self.scout_recontact_since=None
        # If the bounded descent reaches its pressure limit, hold briefly
        # to permit a delayed response, then stop the test if unverified.
        if self.sent==self.goal:
            if self.settled_at is None:self.settled_at=now
            elif now-self.settled_at>=min(self.cfg.timeout,5.):
                self._fail("Encoder did not resume movement within the bounded discovery descent",s,now)
        elif now-self.request_at>=SCOUT_DESCENT_LIMIT/min(self.cfg.discovery_slew,self.cfg.slew)+self.cfg.timeout:
            self._fail("Discovery descent timed out",s,now)

    def _scout_lookup(self):
        """Provisional ascending pressure readings, not equilibrium knots."""
        return self.scout

    def _finish_discovery(self,now,s):
        peak=self.scout_peak_sample
        self.end_height=peak.height
        near=peak.height>=self.cfg.approx_end-self.cfg.end_band
        if self.scout_plateau_seen:
            plateau="near-end plateau (contact lost or equilibrium)" if near else "early plateau; endpoint not verified"
            self.end_reason=("pressure ceiling; "+plateau if self.scout_stop_reason=="pressure ceiling" else plateau)
        else:
            self.end_reason=("pressure ceiling; endpoint not established" if self.scout_stop_reason=="pressure ceiling"
                             else "candidate plateau; endpoint not verified")
        self.range_result=(peak.height,self.scout_peak_p,self.end_reason)
        # The peak may have risen after pressure increases stopped. Extend
        # only the provisional lookup at the last ascending pressure;
        # never mix descending observations into the ascending curve.
        if self.scout and peak.height>self.scout[-1][1]:
            self.scout[-1]=(self.scout[-1][0],peak.height)
        detail=f"Maximum observed {peak.height:.2f} mm at {self.scout_peak_p} mbar; "+self.end_reason
        if self.scout_recontact:
            detail+=f"; descent response {self.scout_recontact[0]:.2f} mm at {self.scout_recontact[1]} mbar"
        if self.mode=="range":
            self._event("scout_end",Sample(s.height,s.roll,s.pitch,False),self.end_reason,now,reason=detail)
            self.direction="down";self.nominal=0
            self._request(ZERO,"range_return",now)
            self.status="Range discovered — returning to parked"
            return
        self.contact_ceiling=min(self.cfg.approx_end,peak.height)-self.cfg.margin
        high=self.contact_ceiling-max(1.,self.cfg.margin)
        lookup=self._scout_lookup()
        if self.scout_onset is None or high<=self.cfg.low+3:
            self._event("scout_end",Sample(s.height,s.roll,s.pitch,False),self.end_reason,now,reason=detail)
            self._fail("Insufficient measured range; no four-point test",s,now);return
        try:
            interpolate_pressure(lookup,self.cfg.low)
            interpolate_pressure(lookup,high)
        except ValueError:
            self._fail("Four-point targets not bracketed by discovery",s,now);return
        self.targets=[self.cfg.low+(high-self.cfg.low)*i/3 for i in range(4)]
        self._event("scout_end",Sample(s.height,s.roll,s.pitch,False),self.end_reason,now,
                    highest_test_mm=high,reason=detail)
        self.direction="down";self.nominal=0
        self._request(ZERO,"scout_return",now)
        self.status="Range discovered — returning to parked before four-point calibration"

    def continue_levels(self, now, sample):
        if self.state!="next_level":
            raise ValueError("No level awaiting confirmation")
        if sample is None or not sample.stable:
            raise ValueError("Wait for a fresh stationary reading before continuing")
        self.last_sample=sample
        self.level_index+=1;self.direction="up"
        self._begin_level(now)

    def _begin_level(self,now,reacquire=False):
        h=self.targets[self.level_index]
        p=interpolate_pressure(self._scout_lookup(),h)
        if self.scout_onset is not None:
            # A moving trace can overestimate the equilibrium pressure.
            # Begin with an earlier observed height and refine at the
            # stationary target. The final point remains downward-only.
            if self.level_index<3:
                p=interpolate_pressure(self._scout_lookup(),max(1.,h-(2. if self.level_index==0 else 8.)))
            elif self.scout_recontact:
                p=min(p,self.scout_recontact[1])
        self.approach_count=0;self.approach_previous=None
        if self.level_index==3 and not reacquire:
            self.high_backoffs=0
            self._level_pressure(p,"high_seek",now)
            self.status="Level 4/4: initial seek / settling"
        else:
            self._level_pressure(p,"reacquire" if reacquire else "level_travel",now)
            self.status=f"Level {self.level_index+1}/4: travel / settling"
        if reacquire and any(b>a for a,b in zip(self.sent,self.goal)):
            self._fail("Endpoint return would increase a valve pressure; inspect range",self.last_sample,now)

    def _highest_active(self):
        return self.mode=="level" and self.level_index==3 and self.state=="waiting"

    def _highest_upper(self):
        # 1 mm target tolerance, but never inside the contact margin.
        return min(self.targets[3]+1.,self.contact_ceiling-.5)

    def _highest_lower(self):
        # A fourth anchor must still be distinctly above the previous
        # recorded measurement; do not qualify a duplicate lower point.
        return (self.last_level_height if self.last_level_height is not None else self.targets[2])+.5

    def _high_backoff(self,now,s,reason):
        if self.high_backoffs>=MAX_HIGHEST_BACKOFFS or min(self.sent)<=0:
            self._fail("Highest point: encoder did not return to a usable range within the descent limit",s,now)
            return
        # The old request may have been interrupted mid-slew, so retain
        # the differential offsets of the actual last sent vector.
        d=min(self.cfg.step,min(self.sent))
        words=tuple(v-d for v in self.sent)
        self.level_offsets=tuple(v-self.sent[FL] for v in self.sent)
        self.nominal=words[FL]
        self.high_backoffs+=1
        self.direction="down"
        self._request(words,"high_backoff",now)
        self.status=f"Level 4/4: stepping down for encoder contact ({self.high_backoffs}/{MAX_HIGHEST_BACKOFFS})"
        self._event("highest_backoff",s,reason,now,reason=f"Down {d} mbar; {reason}")

    def _highest_settled(self,now,s,elapsed):
        self._event("highest_approach",s,"settled",now,settle_s=elapsed)
        if s.height>self._highest_upper() or (self.last_sample is not None and self.last_sample.height>=self.contact_ceiling):
            self._high_backoff(now,s,"Settled highest reading above target / contact margin")
            return
        if s.height<=self._highest_lower():
            self._fail("Highest point: descended to or below previous measurement; no distinct upper anchor",s,now)
            return
        # Any lower, valid, settled height is acceptable for this point.
        # Never chase a nominal height upwards after the initial seek.
        self._start_levelling(now,s)

    def _approach_point(self,now,s,elapsed):
        target=self.targets[self.level_index]
        self._event("approach",s,"settled",now,settle_s=elapsed)
        # Refine common pressure without discarding prior differential trim.
        err=target-s.height
        # Anchor heights need not equal the nominal height exactly. We use
        # the actual measured height for the D-to-P lookup. If already level
        # in the existing +/-5 mm approach band, do not chase nominal height.
        already_level = self.predicted_level_span(s) <= self.cfg.level_spread_tol
        if abs(err)>self.cfg.level_approach_tol and not (abs(err)<=5 and already_level) and self.approach_count<8:
            d=max(1,self.cfg.step//4)
            if self.approach_previous is None and self.scout_onset is not None:
                try:
                    lookup=self._scout_lookup()
                    slope=(interpolate_pressure(lookup,target+1)-interpolate_pressure(lookup,target-1))/2
                    d=max(1,min(self.cfg.step,int(round(.8*abs(err*slope)))))
                except ValueError:pass
            if self.approach_previous is not None:
                p0,h0=self.approach_previous
                if abs(s.height-h0)>.05 and (self.nominal-p0)*(s.height-h0)>0:
                    d=max(1,min(self.cfg.step,int(round(.8*abs(err*(self.nominal-p0)/(s.height-h0))))))
            lo,hi=self._pressure_bounds()
            p=max(lo,min(hi,self.nominal+(d if err>0 else -d)))
            if p!=self.nominal:
                self.approach_previous=(self.nominal,s.height)
                self.approach_count+=1
                self._level_pressure(p,"approach",now)
                return
        if abs(err)>5:
            self._fail("Could not approach nominal height within 5 mm; inspect scout and pressure step",s,now)
            return
        self._start_levelling(now,s)

    def _start_levelling(self,now,s):
        self.base=self.goal
        self.before=s
        self.level_start=now
        self.tolerance=.1
        self.jac=[]
        if self._within(s):
            self._level_done(now,s,self._level_quality(s))
        else:
            self._probe(now,s,ROLL,"probe_roll")

    def _angle_error(self,s):
        return max(abs(s.roll-self.cfg.target_roll),abs(s.pitch-self.cfg.target_pitch))

    def _level_quality(self,s):
        # Same legacy angular qualification envelope; explicitly distinguish
        # the tighter dimensional target from a useful angular fallback.
        if self.predicted_level_span(s)<=self.cfg.level_spread_tol and self._angle_error(s)<=.2:
            return "preferred"
        return "acceptable" if self._angle_error(s)<=.2 else "unsuccessful"

    def _within(self,s):
        # Stop immediately on a sufficiently level settled observation, even
        # midway through identifying the two trim axes. Preserve the prior
        # angular early-acceptance criterion rather than forcing extra searches.
        return ((self.predicted_level_span(s)<=self.cfg.level_spread_tol and self._angle_error(s)<=.2)
                or self._angle_error(s)<=self.tolerance)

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
        self._level_done(now,s,self._level_quality(s) if self._within(s) else "unsuccessful",reason)

    def _level_result(self,now,s,elapsed):
        self._event("trim",s,"settled",now,settle_s=elapsed)
        dt=now-self.level_start
        if dt>=self.cfg.preferred_time:
            self.tolerance=.2
        if self._within(s):
            self._level_done(now,s,self._level_quality(s))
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
        if self._highest_active():
            if s.height<=self._highest_lower():
                self._fail("Highest point: not distinctly above previous measurement after trim",s,now);return
            if s.height>self._highest_upper():
                self._high_backoff(now,s,"Highest-point trim exceeded upper target");return
            if self.high_backoffs or abs(s.height-self.targets[3])>1:
                details=f"Highest target {self.targets[3]:.1f} mm; actual {s.height:.1f} mm; {self.high_backoffs} downward steps"
                reason=(reason+"; " if reason else "")+details
        self.pending_level=dict(sample=s,result=result,reason=reason,initial=self.before,
                                initial_words=self.base,final_words=self.goal,elapsed=now-self.level_start)
        self.state="manual_measure"; self.status=f"Level {self.level_index+1}/4: {result}. Enter manual top heights."
        if self.mode=="level" and self.level_index==3:
            self.status=f"Level 4/4: {result} at {s.height:.1f} mm (target {self.targets[3]:.1f} mm). Enter manual top heights."
        self._event("level_result",s,result+((": "+reason) if reason else ""),now,
                    initial=self.before,initial_words=self.base,level_s=now-self.level_start,reason=reason)

    def record_manual(self,now,live,avg,manual_top,skip=False):
        if self.state!="manual_measure" or self.pending_level is None:
            raise ValueError("No level result awaiting manual readings")
        if live is None or avg is None or not avg.stable:
            raise ValueError("Wait for fresh stable measurement before recording")
        # Preserve manual observations separately when drift prevents
        # qualification. A rejected reading is never a calibration anchor.
        manual={}
        for pt in ("FL","FR","RC"):
            top=None if skip else manual_top.get(pt)
            absolute,lift=corrected_manual(top,self.cfg.plate,self.cfg.seated_contact)
            manual[pt]=(top,absolute,lift)
        # Do not automatically move the platform once manual measurement is
        # enabled. A drift outside the fourth point's usable range is a fault.
        if self.mode=="level" and self.level_index==3 and (
                max(live.height,avg.height)>self._highest_upper() or avg.height<=self._highest_lower()):
            self._event("manual_drift",avg,"outside usable range; not qualified",now,manual=manual)
            self._fail("Highest-point reading no longer in usable range; inspect and save partial test",avg,now)
            raise ValueError(self.status)
        # Don't claim that old angles/height remained valid while measuring.
        original=self.pending_level
        if not skip and (max(abs(avg.roll-original["sample"].roll),abs(avg.pitch-original["sample"].pitch))>.05 or abs(avg.height-original["sample"].height)>.2):
            self._event("manual_drift",avg,"changed during manual measurement; recheck",now,manual=manual)
            original["sample"]=avg
            original["result"]=self._level_quality(avg)
            self.status="Settled pose changed. Recheck manual readings before recording."
            raise ValueError("Settled pose changed. Recheck manual heights at current pose and record again")
        original["result"]=self._level_quality(avg)
        if not skip and (manual_top.get("FR") is None or manual_top.get("RC") is None):
            raise ValueError("Enter front-right and rear-centre top heights, or explicitly skip")
        self._event("level",avg,original["result"]+(" (manual skipped)" if skip else ""),now,
                    initial=original["initial"],initial_words=original["initial_words"],
                    level_s=original["elapsed"],manual=manual,reason=original["reason"])
        if original["result"] in ("preferred","acceptable") and 0 < avg.height < self.contact_ceiling:
            self.qualified.append((avg.height,tuple(self.sent)))
        self.pending_level=None
        self.last_level_height=avg.height
        # Preserve the actual differential pressure vector for the next move.
        self.level_offsets=tuple(v-self.sent[FL] for v in self.sent)
        if self.level_index==0:
            # Keep the independently measured ascending discovery intact
            # for the remaining targets. Below the first calibrated anchor,
            # only retain compatible low-range knots.
            p=self.sent[FL]
            self.low_scout=[(q,h) for q,h in self._scout_lookup() if q<p and h<avg.height-.05]
        if len(self.qualified)>=2:
            # Keep qualified partial tests available after a hold/return.
            self.calibration=[]
            # Rebuild from recorded points only.
            qualified=sorted(self.qualified)
            if len(qualified)>=2 and all(b[0]>a[0]+.5 and b[1][FL]>a[1][FL] for a,b in zip(qualified,qualified[1:])):
                self.calibration=qualified
                self.calibration_run=self.run_id
                self.calibration_source=""
                h0,w0=qualified[0]
                self.calibration_scout=[(q,h) for q,h in self._scout_lookup() if q<w0[FL] and 0<=h<h0-.05]+[(w0[FL],h0)]
                self.calibration_ceiling=self.contact_ceiling
                self.calibration_end=self.end_height
                self.calibration_reason=self.end_reason
        if self.level_index==3:
            self.state="held";self.status=f"Four levels recorded; {len(self.calibration)} qualified anchors. Return to parked position."
        else:
            self.state="next_level"
            self.status=f"Level {self.level_index+1}/4 recorded. Confirm clear before next height."


    def predicted_level_span(self,s):
        return level_span(s.roll,s.pitch,self.points,self.cfg.target_roll,self.cfg.target_pitch)

    def use_calibration(self, data):
        """Install validated CSV anchors without requesting movement."""
        if self.state not in ("idle", "done") or self.sent != ZERO:
            raise ValueError("Return to the parked position before loading calibration")
        self.seed_points=list(data.get("selected_seeds",[]))
        self.calibration=list(data["anchors"])
        self.calibration_scout=list(data["seed_scout"] if self.seed_points else data["scout"])
        self.calibration_ceiling=data["ceiling"]
        self.calibration_end=data["end"]
        self.calibration_reason=data["reason"]
        self.calibration_run=data["run"]
        self.calibration_source=data["source"]+(" [provisional seeds]" if self.seed_points else "")

    def sweep_high(self):
        # Leave extra room below contact loss; never extrapolate beyond
        # the last selected point or exceed the user's chosen end.
        return min((self.seed_points or self.calibration)[-1][0],
                   self.calibration_ceiling-max(1.,self.cfg.margin),
                   self.cfg.distance_end or float("inf"))

    def _start_distance(self,now):
        if len(self.calibration)<2 or self.calibration_ceiling is None:
            raise ValueError("Load a calibration CSV or record at least two qualified levelling points")
        high=self.sweep_high()
        up=target_heights(high,self.cfg.distance_low_step,self.cfg.distance_mid_step,self.cfg.distance_high_step,self.cfg.distance_start)
        self.run_id+=1
        self.mode="distance";self.cycle=1
        self.targets=up+list(reversed(up[:-1]))
        self.last_good=None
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
        self.distance_seed_source="loaded CSV / scout interpolation" if self.calibration_source else "four-point / scout interpolation"
        words=calibration_seed(self.seed_points or self.calibration,self.calibration_scout,h,interpolate_pressure,self.cfg.ceiling)
        if self.direction=="down" and h in self.distance_up:
            words=self.distance_up[h]
            self.distance_seed_source="ascending distance point"
        self.raw_seed=tuple(words)
        if self.last_good and self.direction==self.last_good[0]:
            # Carry only half the previous successful residual. Keep the
            # absolute trim envelope referenced to the unmodified lookup.
            limit=min(self.cfg.correction,self.cfg.trim_limit)
            candidate=tuple(v+max(-limit,min(limit,round(d*.5))) for v,d in zip(words,self.last_good[1]))
            if all(0<=v<=self.cfg.ceiling for v in candidate) and candidate!=words:
                words=candidate
                self.distance_seed_source+=" + prior correction"
        self.distance_seed=tuple(words)
        self.last_height_step=None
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
                   for v,b in zip(words,self.distance_seed)) and all(abs(v-b)<=self.cfg.trim_limit for v,b in zip(words,self.raw_seed))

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
            if span<=self.cfg.distance_level_tol:
                # The probe has already achieved the required level. If
                # only height remains wrong, do not perturb the other axis.
                # Discard an incomplete response matrix before common lift.
                self.jac=[]
            else:
                old=self.probe_from
                self.jac.append(((s.roll-old.roll)/self.probe_amount,
                                 (s.pitch-old.pitch)/self.probe_amount))
                if self.action=="probe_roll":
                    self._probe(now,s,PITCH,"probe_pitch");return
        # A tilt probe itself changes lift. Use the measured response
        # before adjusting common pressure, rather than discarding it.
        if len(self.jac)==2 and span>self.cfg.distance_level_tol and (
                self.action=="probe_pitch" or abs(err)<=2 or self.action=="distance_height"):
            self._correct(now,s)
            return
        # Re-correct lift after inclination trims. Change all six by the same
        # bounded increment, keeping the learned differential offsets.
        if abs(err)>self.cfg.distance_height_tol:
            slope=pressure_slope(self.seed_points or self.calibration,self.calibration_scout,target,
                                 interpolate_pressure,self.cfg.ceiling)
            if self.action=="distance_height" and self.last_height_step:
                old,delta=self.last_height_step
                response=s.height-old
                if abs(response)>.2 and response*delta>0:
                    slope=max(.5*slope,min(2*slope,delta/response))
                elif err*delta>0 and abs(response)<.2:
                    slope=max(slope,1.5*abs(delta/err))
            d=int(round(max(-self.cfg.correction,min(self.cfg.correction,.8*err*slope))))
            if d==0:d=1 if err>0 else -1
            for _ in range(10):
                words=tuple(v+d for v in self.goal)
                if d and self._distance_allowed(words):
                    self.nominal=words[FL]
                    self.last_height_step=(s.height,d)
                    self.base=words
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
            self._fail(f"Stopped at {h:.1f} mm: error {err:+.2f} mm, spread {span:.2f} mm, "
                       f"roll {s.roll-self.cfg.target_roll:+.3f}°, pitch {s.pitch-self.cfg.target_pitch:+.3f}°; "
                       f"{reason or 'outside relaxed bounds'}. Save test CSVs.",s,now)
            return
        self.last_good=(self.direction,tuple(v-b for v,b in zip(self.sent,self.raw_seed))) if within else None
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
