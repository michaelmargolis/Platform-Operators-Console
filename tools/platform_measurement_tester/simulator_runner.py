"""Accelerated offline regression of the actual pressure Controller, no Qt/network.

Run from POC root: python -m tools.platform_measurement_tester.simulator_runner
"""
import argparse
import csv
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time

from . import __version__
from .pressure import Controller, Settings, Sample, ZERO, slew
from .measurement import (History, SKEW_S, axis_mapping, gravity_up, tilt,
                          encoder_window, attitude_window)
from .realistic_simulator import RealisticPlant, load_model, SCENARIOS, MODEL_PATH

DT=.05
MAPPING=axis_mapping("X,Y,Z")

# Independent cases, so a failed anchor test cannot hide distance-sweep bugs.
CASES={
    "range": ("range","nominal",None),
    "four-point": ("level","nominal",None),
    "calibrated-sweep": ("level","nominal",None),
    "pressure-sweep": ("sweep","nominal",None),
    "manual": ("manual","nominal",None),
    "low-sweep": ("distance","nominal",30.),
    "full-sweep": ("distance","nominal",None),
    "slow": ("distance","slow",30.),
    "hysteresis": ("distance","hysteresis",30.),
    "coupled": ("distance","coupled",30.),
    "noise": ("distance","noise",30.),
    "holdout-offset": ("distance","holdout-offset",30.),
    "contact": ("range","contact",None),
    "encoder-drop": ("range","encoder-drop",None),
    "imu-drop": ("range","imu-drop",None),
    "inverted": ("range","inverted",None),
    "abort": ("range","nominal",None),
}

class Harness:
    def __init__(self,cfg,scenario,model,window=2.):
        self.controller=Controller(cfg)
        self.plant=RealisticPlant(scenario,model,payload=cfg.payload)
        self.window=window
        self.eh=History(256); self.ah=History(256)
        self.sent=ZERO;self.n=0
        self.events=[]; self.max_sent=0;self.max_actual=0.;self.contact_losses=0
        self.last_contact=True
        self.fast_frames=0;self.moving_frames=0;self.max_rate=0.
        self.live=self.avg=None
        for _ in range(math.ceil(window/DT)+3):self.acquire()
    @property
    def now(self):return self.n*DT
    def acquire(self):
        self.n+=1
        t=self.now
        enc,angle,_,_=self.plant.frames(self.sent,t)
        obs=self.plant.last_observation
        self.max_actual=max(self.max_actual,obs.actual_height)
        if self.last_contact and not obs.contact:self.contact_losses+=1
        self.last_contact=obs.contact
        if enc is not None:self.eh.add(t,enc)
        if angle is not None:self.ah.add(t,angle)
        e,a=self.eh.latest(t),self.ah.latest(t)
        self.live=self.avg=None
        if e is None or a is None or abs(e.time-a.time)>SKEW_S:return
        r,p=tilt(gravity_up(a.value,MAPPING))
        self.live=Sample(-e.value.positions[0],r,p)
        end=min(e.time,a.time)
        ew,aw=self.eh.window(t,self.window,end),self.ah.window(t,self.window,end)
        if ew and aw:
            h,hs=encoder_window(ew,0); up,span=attitude_window(aw,MAPPING)
            r,p=tilt(up)
            self.avg=Sample(-h,r,p,hs<=.2 and span<=.05)
    def collect(self):
        obs=self.plant.last_observation
        for e in self.controller.take_events():
            e["model_actual_height_mm"]=obs.actual_height
            e["model_contact"]=obs.contact
            self.events.append(e)
    def step(self):
        self.acquire()
        c=self.controller
        c.tick(self.now,self.live,self.avg,self.sent)
        self.collect()
        if c.transmit:
            old=self.sent
            self.sent=slew(self.sent,c.goal,c.command_slew*DT)
            rate=max(abs(a-b) for a,b in zip(old,self.sent))/DT
            if rate>0:self.moving_frames+=1
            if rate>c.cfg.slew:self.fast_frames+=1
            self.max_rate=max(self.max_rate,rate)
        c.sent=self.sent
        self.max_sent=max(self.max_sent,max(self.sent))
    def record(self):
        c=self.controller
        # Synthetic manual ruler reading from ACTUAL rigid platform pose,
        # not from the disengaged encoder (0.1 mm quantization).
        manual=self.plant.manual_top_heights(c.points,c.cfg.plate,c.cfg.seated_contact)
        c.record_manual(self.now,self.live,self.avg,manual)
        self.collect()

def regression_fixture(model,payload):
    if payload==0:return model["test_fixture"]
    if "loaded_fixture" in model and abs(payload-model["loaded_fixture"]["payload"])<1e-6:
        return model["loaded_fixture"]
    raise ValueError("Capture-seeded regression requires a measured fixture payload (0 or 83 kg)")


def run_case(name,model,settings,limit_s=3600,window=2.):
    mode,scenario,end=CASES[name]
    cfg=replace(settings,distance_end=end if end is not None else settings.distance_end)
    if name=="pressure-sweep":cfg=replace(cfg,cycles=1)
    h=Harness(cfg,scenario,model,window)
    c=h.controller
    if mode=="distance":
        fixture=dict(regression_fixture(model,cfg.payload))
        fixture["source"]="OFFLINE regression fixture: "+fixture["source"]
        c.use_calibration(fixture)
    if mode=="manual":c.manual((1500,)*6,h.now)
    else:c.start(mode,h.now,h.avg)
    start=h.now
    abort_sent=None; abort_at=None
    fault_at=None; fault_sent=None; fault_held=True
    record_errors=0; anchors=0; error=""
    chain_started=False; manual_recorded=False
    try:
        while h.now-start<limit_s:
            h.step()
            if c.state=="fault":
                fault_at=h.now;fault_sent=h.sent
                # Advance plant and controller for 2 more seconds to prove
                # no further commanded increases after the fault.
                for _ in range(40):
                    h.step()
                    if h.sent!=fault_sent:fault_held=False
                break
            if name=="abort" and abort_at is None and max(h.sent)>=1000:
                abort_at=h.now;abort_sent=h.sent;c.hold()
            if abort_at is not None:
                if h.sent!=abort_sent:fault_held=False
                if h.now-abort_at>=2:break
                continue
            if c.state=="manual_measure" and h.avg and h.avg.stable:
                try:h.record()
                except ValueError:
                    record_errors+=1
                    if record_errors>12:raise
            elif c.state=="next_level" and h.avg and h.avg.stable:
                c.continue_levels(h.now,h.avg)
            elif c.state=="held" and mode=="level":
                anchors=len(c.calibration)
                c.return_floor(h.now)
            elif c.state=="held" and mode=="manual":
                manual_recorded=bool(h.live and h.live.height>0)
                c.return_floor(h.now)
            elif c.state=="done" or (mode in ("level","manual") and c.state=="idle"):
                if h.avg and h.avg.stable and abs(h.avg.height)<=1 and h.sent==ZERO:
                    if name=="calibrated-sweep" and not chain_started and anchors>=2:
                        c.start("distance",h.now,h.avg)
                        chain_started=True
                    else:break
    except Exception as ex:
        error=f"{type(ex).__name__}: {ex}"
    h.collect()
    events=h.events
    points=[e for e in events if e["kind"]=="distance_step"]
    levels=[e for e in events if e["kind"]=="level"]
    statuses=[e["status"] for e in points]
    parked=h.sent==ZERO and h.avg is not None and h.avg.stable and abs(h.avg.height)<=1
    if name in ("encoder-drop","imu-drop","inverted"):
        expected="fault held; no further pressure change"
        matched=("Negative lift" if name=="inverted" else "Sensor data stale/missing")
        passed=bool(fault_at is not None and matched in c.status and fault_held)
    elif name=="abort":
        expected="operator hold; no further pressure change"
        passed=abort_at is not None and c.state=="held" and fault_held
    elif name=="calibrated-sweep":
        expected="four qualified anchors, full up/down distance sweep using these anchors, parked"
        passed=anchors==4 and chain_started and c.state=="done" and parked and len(points)==len(c.targets) and all(s=="preferred" for s in statuses)
    elif mode=="manual":
        expected="manual pressure reached settled nonzero lift; return to parked"
        passed=manual_recorded and parked and c.state=="idle"
    elif mode=="sweep":
        expected="one ascending/descending pressure cycle, parked"
        sweep_events=[e for e in events if e["kind"]=="pressure_step"]
        passed=c.state=="done" and parked and bool(sweep_events)
    elif mode=="range":
        expected="endpoint classified; return to parked"
        passed=c.state=="done" and parked and c.range_result is not None
        if cfg.payload==0:
            passed=passed and h.contact_losses>0
            if name=="contact":passed=passed and "early plateau" in c.end_reason
            else:passed=passed and "near-end plateau" in c.end_reason
        else:
            # The loaded physical run ended at the pressure ceiling rather
            # than demonstrating encoder contact loss.
            passed=passed and ("pressure ceiling" in c.end_reason or h.contact_losses>0)
    elif mode=="level":
        expected="four recorded and qualified anchors; return to parked"
        passed=len(levels)==4 and anchors==4 and parked
    else:
        expected="all targets within preferred height and spread tolerances; return to parked"
        passed=c.state=="done" and parked and len(points)==len(c.targets) and all(s=="preferred" for s in statuses)
    passed=bool(passed and not error)
    milestones={}
    for e in events:
        if e["kind"] in ("scout_onset","scout_min","scout_peak","scout_recontact","scout_end","scout_parked"):
            milestones[e["kind"]+"_s"]=round(e["now"]-start,2)
        elif e["kind"]=="level":
            milestones[f"level_{e['level']}_s"]=round(e["now"]-start,2)
    result={"case":name,"mode":("distance" if name=="calibrated-sweep" else mode),"scenario":scenario,"pass":passed,"expected":expected,
            "state":c.state,"status":error or c.status,"simulated_seconds":round(h.now-start,2),
            "parked":bool(parked),"max_command_rate_mbar_s":h.max_rate,
            "pressure_moving_seconds":round(h.moving_frames*DT,2),"fast_moving_seconds":round(h.fast_frames*DT,2),
            "milestones":milestones,"max_command_mbar":h.max_sent,"max_actual_height_model_mm":round(h.max_actual,2),
            "contact_losses":h.contact_losses,"endpoint_mm":c.end_height,"endpoint_reason":c.end_reason,
            "targets":len(c.targets),"recorded_distance_points":len(points),
            "preferred":statuses.count("preferred"),"acceptable":statuses.count("acceptable"),
            "outside_tolerance":statuses.count("outside tolerance"),"pressure_steps":sum(e["kind"]=="pressure_step" for e in events),"recorded_levels":len(levels),
            "qualified_anchors":anchors or len(c.calibration),
            "worst_height_error_mm":max((abs(e["height_error_mm"]) for e in points),default=None),
            "worst_level_span_mm":max((e["level_span_mm"] for e in points),default=None),
            "max_target_mm":max(c.targets,default=None),"worst_distance_adjustments":max((e.get("distance_adjustments",0) for e in points),default=None),
            "no_change_after_fault_or_hold":fault_held if fault_at is not None or abort_at is not None else None,
            "manual_rechecks":record_errors,"payload_kg":cfg.payload,"fixture":(model["fixture_source"] if cfg.payload==0 else model["loaded_fixture_source"])["file"] if mode=="distance" else None}
    if points and not passed and statuses.count("acceptable") and c.state=="done":
        result["status"]+=f" {statuses.count('acceptable')} point(s) acceptable but not within preferred tolerance."
    if name=="calibrated-sweep" and not chain_started:result["status"]="Distance sweep not started: "+result["status"]
    if h.now-start>=limit_s and not passed:result["status"]="Virtual time limit: "+result["status"]
    rows=[]
    for e in events:
        sample=e.get("sample")
        rows.append({"case":name,"elapsed_s":round(e["now"]-start,2),"kind":e["kind"],"state":e["event_state"],
                     "action":e["action"],"status":e["status"],"direction":e["direction"],
                     "point":e["level"],"target_mm":e["target_mm"],
                     "height_mm":sample.height if sample else None,"roll_deg":sample.roll if sample else None,
                     "pitch_deg":sample.pitch if sample else None,"level_span_mm":e.get("level_span_mm"),
                     "height_error_mm":e.get("height_error_mm"),"adjustments":e.get("distance_adjustments"),
                     "reason":e.get("reason",""),"model_actual_height_mm":e["model_actual_height_mm"],"model_contact":e["model_contact"],**{f"command_mbar_{i}":v for i,v in enumerate(e["sent"])}})
    return result,rows

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scenario",choices=["all",*CASES],default="all",help="Regression case or all")
    p.add_argument("--output",type=Path,default=Path("simulator_results"))
    p.add_argument("--compare",type=Path,help="Previous report.json")
    p.add_argument("--model",type=Path,default=MODEL_PATH)
    p.add_argument("--settings",type=Path,help="Optional JSON containing Settings fields (or tester pressure config)")
    p.add_argument("--limit-s",type=float,default=3600,help="Maximum virtual seconds per case")
    p.add_argument("--payload",type=float,help="Override payload (0 or 83 kg for capture-seeded tests)")
    args=p.parse_args(argv)
    if not math.isfinite(args.limit_s) or args.limit_s<=0:p.error("Virtual time limit must be positive")
    cfg=Settings();window=2.
    if args.settings:
        data=json.loads(args.settings.read_text(encoding="utf-8"))
        window=float(data.get("window_s",2.))
        cfg=Settings(**{k:v for k,v in data.get("pressure",data).items() if k in vars(cfg)})
    if args.payload is not None:cfg=replace(cfg,payload=args.payload)
    cfg.validate()
    if not .5<=window<=10 or cfg.dwell<window:p.error("Window must be 0.5–10 s and no longer than dwell")
    model=load_model(args.model)
    model_hash=hashlib.sha256(args.model.read_bytes()).hexdigest()
    cases=list(CASES) if args.scenario=="all" else [args.scenario]
    if args.scenario=="all" and cfg.payload!=0:cases.remove("holdout-offset")
    if cfg.payload!=0 and "holdout-offset" in cases:p.error("Holdout offset scenario uses unloaded data only")
    if any(CASES[c][0]=="distance" for c in cases):
        try:fixture=regression_fixture(model,cfg.payload)
        except ValueError as exc:p.error(str(exc))
        if any(w>cfg.ceiling for _,words in fixture["seeds"] for w in words):
            p.error("Configured pressure ceiling is below regression fixture commands")
        if cfg.target_roll!=0 or cfg.target_pitch!=0:p.error("Bundled fixture uses zero roll/pitch target")
        if cfg.approx_end-cfg.margin<fixture["ceiling"]:
            p.error("Configured contact margin is smaller than the bundled fixture range")
    args.output.mkdir(parents=True,exist_ok=True)
    results=[];rows=[]
    begin=time.monotonic()
    for case in cases:
        result,events=run_case(case,model,cfg,args.limit_s,window)
        results.append(result);rows.extend(events)
        print(f"{case:14s} {'PASS' if result['pass'] else 'FAIL'} | {result['status']}",flush=True)
    report={"version":__version__,"utc":datetime.now(timezone.utc).isoformat(),
            "model_sha256":model_hash,
            "model_holdout_metrics":model.get("runtime_holdout_metrics",model["holdout_metrics"]),"settings":asdict(cfg),"window_s":window,
            "wall_seconds":round(time.monotonic()-begin,2),"results":results}
    if args.compare:
        old=json.loads(args.compare.read_text(encoding="utf-8"))
        previous={r["case"]:r for r in old["results"]}
        report["comparison"]={"same_model":old["model_sha256"]==report["model_sha256"],
                              "same_settings":old["settings"]==json.loads(json.dumps(report["settings"])) and old["window_s"]==window,
                              "cases":[{"case":r["case"],"previous_pass":previous[r["case"]]["pass"],"current_pass":r["pass"],
                                        "previous_status":previous[r["case"]]["status"],"current_status":r["status"],
                                        "previous_simulated_seconds":previous[r["case"]]["simulated_seconds"],
                                        "current_simulated_seconds":r["simulated_seconds"]}
                                       for r in results if r["case"] in previous]}
    (args.output/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    if rows:
        with (args.output/"events.csv").open("w",newline="",encoding="utf-8") as f:
            out=csv.DictWriter(f,fieldnames=list(rows[0]));out.writeheader();out.writerows(rows)
    lines=["# Offline simulator regression","",f"Tester {__version__}; {sum(r['pass'] for r in results)}/{len(results)} cases passed; {report['wall_seconds']} s wall time.","",
           "This is simulated commissioning evidence, not validation of live platform behaviour.",
           "", "| Case | Result | Points / targets | Simulated seconds | Status |","|---|---|---:|---:|---|"]
    for r in results:
        counts=f"{r['recorded_distance_points']}/{r['targets']}" if r["mode"]=="distance" else f"{r['recorded_levels']}/4" if r["mode"]=="level" else "—"
        lines.append(f"| {r['case']} | {'PASS' if r['pass'] else 'FAIL'} | {counts} | {r['simulated_seconds']:.1f} | {r['status'].replace('|','/')} |")
    if args.compare:
        comp=report["comparison"]
        lines.extend(["","## Comparison",f"Same model: {comp['same_model']}; same settings: {comp['same_settings']}",""])
        lines.extend(["| Case | Previous s | Current s | Change s | Result |","|---|---:|---:|---:|---|"])
        for row in comp["cases"]:
            a,b=row["previous_simulated_seconds"],row["current_simulated_seconds"]
            lines.append(f"| {row['case']} | {a:.1f} | {b:.1f} | {b-a:+.1f} | {'PASS' if row['previous_pass'] else 'FAIL'} → {'PASS' if row['current_pass'] else 'FAIL'} |")
    (args.output/"report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    return 0 if all(r["pass"] for r in results) else 1

if __name__=="__main__":raise SystemExit(main())
