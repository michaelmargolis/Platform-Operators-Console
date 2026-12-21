"""Offline, empirical pressure-response plant. Never sends pressure commands.

Fit to physical 0 kg and 83 kg payload captures; not a physical/safety model.
Pressure inputs are commanded mbar, NOT measured muscle pressures.
"""
import json
import math
import random
from pathlib import Path
from dataclasses import dataclass
from .pressure import FL, ROLL, PITCH
from .protocols import EncoderFrame
from .measurement import axis_mapping, gravity_up, predict

MODEL_PATH = Path(__file__).with_name("simulator_model.json")
KNOTS = (500, 800, 1200, 1600, 2000, 2600, 3200, 4000, 4800, 5200, 6000)
SCENARIOS = {
    "nominal": "Fitted 0/83 kg response, lag, hysteresis and encoder contact loss",
    "slow": "Twice the response/creep time; more drift",
    "hysteresis": "Wider synthetic reversal deadband",
    "coupled": "Weaker cross-coupled levelling response",
    "contact": "Earlier 185 mm encoder contact loss and 2 mm re-engagement hysteresis",
    "noise": "Repeatable additional encoder/IMU noise",
    "holdout-offset": "Unloaded low-range response offset measured in the later failed live sweep",
    "encoder-drop": "Encoder stops reporting after 8 s of movement",
    "imu-drop": "IMU stops reporting after 8 s of movement",
    "inverted": "Incorrect encoder direction (deliberate diagnostic fault)",
}


def features(p, words):
    # Cumulative piecewise-linear segments, then two independent trim axes.
    # The logs have equal channels 1/2 and 3/4; arbitrary six-axis dynamics
    # are not identifiable. Project only onto the two observed trim patterns.
    bases = [max(0., min(p - a, b - a))/1000 for a, b in zip(KNOTS, KNOTS[1:])]
    d = [w-words[FL] for w in words]
    for axis in (ROLL, PITCH):
        bases.append(sum(x*y for x,y in zip(d,axis))/sum(x*x for x in axis)/100)
    return bases


def load_model(path=MODEL_PATH):
    with Path(path).open(encoding="utf-8") as f:
        model = json.load(f)
    if model["schema"] != 1 or model["knots_mbar"] != list(KNOTS):
        raise ValueError("Unsupported simulator model")
    return model


@dataclass(frozen=True)
class Observation:
    actual_height: float
    height: float
    roll: float
    pitch: float
    contact: bool
    encoder_fresh: bool
    imu_fresh: bool
    actual_roll: float
    actual_pitch: float


class RealisticPlant:
    def __init__(self, scenario="nominal", model=None, seed=17, payload=0.):
        if scenario not in SCENARIOS:
            raise ValueError("Unknown simulator scenario")
        if not math.isfinite(payload) or payload < 0:
            raise ValueError("Payload must be finite/nonnegative")
        self.model=load_model() if model is None else model
        self.scenario=scenario
        self.random=random.Random(seed)
        self.payload=payload
        self.fast=[0.]*len(features(0,(0,)*6))
        self.slow=self.fast.copy()
        self.play=0.
        self.last=None
        self.movement_start=None
        self.contact=True
        self.last_observation=None

    def response(self):
        """Interpolate measured endpoint responses. Clamp outside observations."""
        m=self.model
        other=m.get("loaded_response")
        if not other:
            return m
        mix=max(0.,min(1.,self.payload/other["payload_kg"]))
        if mix==0:return m
        if mix==1:return other
        return {**{k:m[k]+mix*(other[k]-m[k]) for k in
                   ("play_width_mbar","fast_tau_s","slow_tau_s","slow_fraction","reversible_fraction")},
                "coefficients":[[a+mix*(b-a) for a,b in zip(row,alt)]
                                for row,alt in zip(m["coefficients"],other["coefficients"])]}

    def advance(self, words, now):
        if len(words)!=6 or any(not math.isfinite(w) or not 0<=w<=6000 for w in words):
            raise ValueError("Expected six simulated pressure words in 0–6000 mbar")
        if self.last is not None and now < self.last-1e-9:
            raise ValueError("Simulation clock must not go backwards")
        dt=0. if self.last is None else max(0.,now-self.last)
        self.last=now
        if any(words) and self.movement_start is None:
            self.movement_start=now
        elapsed=0. if self.movement_start is None else now-self.movement_start
        m=self.response()
        s=self.scenario
        # Retain legacy model replay; the new model uses measured endpoint fits.
        p=float(words[FL]) if "loaded_response" in self.model else max(0.,words[FL]-self.payload*3.)
        width=m["play_width_mbar"]*(1.8 if s=="hysteresis" else 1.)
        self.play=max(p-width/2,min(p+width/2,self.play))
        reversible=m.get("reversible_fraction",0.)
        f=features((1-reversible)*self.play+reversible*p,words)
        scale=2. if s=="slow" else 1.
        a=-math.expm1(-dt/(m["fast_tau_s"]*scale))
        # No sustained pneumatic support at zero commanded pressure.
        # The fitted exponential creep is not a model of floor contact;
        # accelerate its decay as all valves vent. This is an explicit
        # synthetic assumption, not a fitted emergency/parking time.
        venting=max(words)==0
        b=-math.expm1(-dt/((min(m["slow_tau_s"],4.) if venting else m["slow_tau_s"])*scale))
        for i,val in enumerate(f):
            self.fast[i]+=a*(val-self.fast[i])
            self.slow[i]+=b*(val-self.slow[i])
        creep=min(.45,m["slow_fraction"]*(1.6 if s=="slow" else 1.))
        x=[(1-creep)*v+creep*w for v,w in zip(self.fast,self.slow)]
        if s=="coupled":
            u,v=x[-2:]
            x[-2:]=[.45*u+.3*v,.45*v-.25*u]
        h,r,p=(sum(a*b for a,b in zip(vals,x)) for vals in m["coefficients"])
        # Floor and contact limit are separate: the platform can continue
        # rising after the spring-loaded finger loses contact.
        h=max(0.,h)
        # A separate stress variant driven by the residuals of the later
        # physical sweep. It is NOT independent validation or a corrected
        # nominal fit; there are no observations beyond the low range.
        if s=="holdout-offset" and self.payload==0:
            curve=self.model["holdout_residual_curve"]
            for (lo,*a0),(hi,*b0) in zip(curve,curve[1:]):
                if lo<=h<=hi:
                    f=(h-lo)/(hi-lo)
                    dh,dr,dp=(a+(b-a)*f for a,b in zip(a0,b0))
                    h=max(0.,h+dh);r+=dr;p+=dp
                    break
        if h<.2 and max(words)<800:
            h=r=p=0.
        limit=185. if s=="contact" else self.model["encoder_limit_mm"]
        if h>=limit:
            self.contact=False
        elif h<limit-(2. if s=="contact" else .2):
            self.contact=True
        height=h if self.contact else limit
        actual_roll,actual_pitch=r,p
        if s=="noise":
            height+=self.random.uniform(-.035,.035)
            r+=self.random.uniform(-.009,.009)
            p+=self.random.uniform(-.009,.009)
        height=round(height,2)
        r,p=round(r,4),round(p,4)
        if s=="inverted":height=-height
        obs=Observation(h,height,r,p,self.contact,
                        not(s=="encoder-drop" and elapsed>=8),
                        not(s=="imu-drop" and elapsed>=8),actual_roll,actual_pitch)
        self.last_observation=obs
        return obs

    def manual_top_heights(self, points, plate=6., parked_contact=0.):
        """Synthetic independent ruler heights, using unclipped truth."""
        o=self.last_observation
        if o is None:raise ValueError("No simulator observation")
        mapping=axis_mapping("X,Y,Z")
        heights=predict(o.actual_height,"FL",points,
                        gravity_up((o.actual_roll,o.actual_pitch,0.),mapping),
                        gravity_up((0.,0.,0.),mapping))
        return {k:round(v+plate+parked_contact,1) for k,v in heights.items()}

    def frames(self, words, now, channel=0):
        obs=self.advance(words,now)
        readings=[0.]*6;readings[channel]=-obs.height
        angle=(obs.roll,obs.pitch,0.)
        return (EncoderFrame(tuple(readings),int(now*1000)%2**32) if obs.encoder_fresh else None,
                angle if obs.imu_fresh else None,
                gravity_up(angle,axis_mapping("X,Y,Z")) if obs.imu_fresh else None,
                (0.,0.,0.) if obs.imu_fresh else None)
