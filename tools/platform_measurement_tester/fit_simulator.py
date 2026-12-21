"""Offline refit of empirical plant from independent physical full.csv logs.

Optional dependencies: numpy, scipy. Runtime simulator uses only stdlib.
Training and holdout must be separate sessions.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from .realistic_simulator import KNOTS, features, MODEL_PATH, RealisticPlant
from .pressure import Settings, interpolate_pressure
from .distance import read_calibration, DEFAULT_POINTS


def load_stream(path, payload=0.):
    import numpy as np
    rows={}
    with open(path,newline="",encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if (r.get("kind")!="stream" or r.get("measurement_source")!="physical"
                or r.get("reference")!="FL" or r.get("encoder_sign")!="-1"
                or r.get("axis_map")!="X,Y,Z"):
                continue
            try:
                if abs(float(r["payload_kg"])-payload)>1e-6:continue
                t=float(r["encoder_host_s"])
                vals=[float(r[f"command_mbar_{i}"]) for i in range(6)]
                vals += [float(r[k]) for k in ("encoder_height_mm","roll_delta_deg","pitch_delta_deg")]
                if abs(float(r["skew_s"]))>.25 or not all(map(math.isfinite,[t]+vals)):continue
            except (ValueError,KeyError,TypeError):continue
            rows[t]=vals
    a=np.asarray([(t,*v) for t,v in sorted(rows.items())])
    if a.ndim!=2 or len(a)<100:raise ValueError("Insufficient compatible physical stream samples")
    # Uniform 5 Hz without overweighting duplicated host timestamps.
    t=a[:,0]-a[0,0]
    grid=np.arange(0,t[-1],.2)
    i=np.maximum(0,np.searchsorted(t,grid,side="right")-1)
    vals=a[i,1:]
    valid=grid-t[i]<=.75
    return grid, vals[:,:6], vals[:,6:],valid


def design(pressure,width,tau,slow_tau,frac,reversible):
    import numpy as np
    from scipy.signal import lfilter
    play=0.; rows=[]
    for w in pressure:
        p=w[5];play=max(p-width/2,min(p+width/2,play))
        rows.append(features((1-reversible)*play+reversible*p,w))
    x=np.array(rows)
    def filt(t):
        a=-math.expm1(-.2/t)
        return lfilter([a],[1,-(1-a)],x,axis=0)
    return (1-frac)*filt(tau)+frac*filt(slow_tau)


def metrics(x,y,ok,coefs,limit):
    import numpy as np
    pred=x@coefs.T
    pred[:,0]=np.clip(pred[:,0],0,limit)
    err=(pred-y)[ok]
    return {"rows":int(ok.sum()),"rmse":np.sqrt(np.mean(err**2,axis=0)).tolist(),
            "mae":np.mean(np.abs(err),axis=0).tolist()}


def runtime_replay(path,model,payload=0.):
    """Evaluate the actual runtime plant, including rounding/contact/venting."""
    import numpy as np
    t,w,y,ok=load_stream(path,payload)
    plant=RealisticPlant(model=model,payload=payload)
    pred=[]
    for now,words in zip(t,w):
        o=plant.advance(words,float(now))
        pred.append((o.height,o.roll,o.pitch))
    return y,np.asarray(pred),ok

def runtime_metrics(path,model,payload=0.):
    import numpy as np
    y,pred,ok=runtime_replay(path,model,payload)
    err=(pred-y)[ok]
    return {"rows":int(ok.sum()),"rmse":np.sqrt(np.mean(err**2,axis=0)).tolist(),
            "mae":np.mean(np.abs(err),axis=0).tolist()}

def residual_curve(path,model):
    """Low-height holdout residual stress fixture, explicitly not a fit."""
    import numpy as np
    y,pred,ok=runtime_replay(path,model)
    curve=[[0.,0.,0.,0.]]
    for lo,hi in ((2,10),(10,15),(15,18),(18,24)):
        use=ok & (y[:,0]>=lo) & (y[:,0]<hi)
        if use.any():
            curve.append([float(np.mean(y[use,0])),*np.mean(y[use]-pred[use],axis=0).tolist()])
    curve.append([30.,0.,0.,0.])
    return curve


def identity(path):
    p=Path(path)
    return {"file":str(p.parent.name+"/"+p.name),
            "sha256":hashlib.sha256(p.read_bytes()).hexdigest()}


def probe_response(paths):
    """Identify local tilt response from settled same-FL pressure probes.

    Common pressure and nominal height are unchanged. Exclude the held-out
    sweep and manual readings; these are measured perturbation differences.
    """
    import numpy as np
    dx=[];dy=[]
    for path in paths:
        previous=None
        with open(path,newline="",encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if (r.get("kind") not in ("approach","highest_approach","trim")
                        or r.get("measurement_source")!="physical" or r.get("reference")!="FL"
                        or r.get("encoder_sign")!="-1" or r.get("axis_map")!="X,Y,Z"):continue
                if (previous and r.get("pressure_action") in ("probe_roll","probe_pitch")
                        and r.get("pressure_level")==previous.get("pressure_level")
                        and r.get("stable")=="True" and previous.get("stable")=="True"):
                    try:
                        a,b=([float(row[f"command_mbar_{i}"]) for i in range(6)] for row in (previous,r))
                        if a[5]==b[5] and a!=b:
                            dx.append(np.array(features(0,b)[-2:])-features(0,a)[-2:])
                            dy.append([float(r[k])-float(previous[k]) for k in ("roll_delta_deg","pitch_delta_deg")])
                    except (ValueError,KeyError):pass
                previous=r
    if len(dx)<4 or np.linalg.matrix_rank(dx)!=2:return None
    return np.linalg.lstsq(dx,dy,rcond=None)[0].T


def fit_response(streams,limit,contact_observed=False,local_tilt=None):
    """Fit shared response to complete sessions, resetting memory per capture."""
    import numpy as np
    from scipy.optimize import lsq_linear
    ys=[y for _,_,y,_ in streams]
    all_y=np.concatenate(ys)
    ok=np.concatenate([ok for _,_,_,ok in streams])
    usable=ok & (all_y[:,0]<limit-2)
    censored=ok & ~usable
    # Near the contact ceiling, use observations as soft lower bounds,
    # not exact true lift. Model continuation is synthetic/unobserved.
    # A small positive continuation slope allows contact loss simulation.
    
    best=None
    for width in (0,100,250,400,600):
        for tau in (.4,1.2,2.5,4.):
            for frac in (0.,.15,.3):
                for reversible in (.25,.5,.75):
                    x=np.concatenate([design(w,width,tau,20.,frac,reversible) for _,w,_,_ in streams])
                    n=x.shape[1]
                    reg=np.eye(n)*.3
                    sm=np.zeros((n-3,n))
                    for j in range(n-3):sm[j,j]=.8;sm[j,j+1]=-.8
                    xh=np.vstack((x[usable],reg,sm))
                    yh0=np.r_[all_y[usable,0],np.zeros(len(reg)+len(sm))]
                    lower=np.r_[np.zeros(n-2),[-np.inf]*2]
                    if contact_observed:lower[n-4:n-2]=5.
                    bounds=(lower,np.full(n,np.inf))
                    hc=lsq_linear(xh,yh0,bounds=bounds,lsq_solver="exact").x
                    if contact_observed and censored.any():
                        # Iterative soft hinge: penalise predictions BELOW
                        # measured ceiling; don't penalise excess true lift.
                        for _ in range(3):
                            below=censored & ((x@hc)<all_y[:,0]+.5)
                            if not below.any():break
                            hc=lsq_linear(np.vstack((xh,x[below])),
                                          np.r_[yh0,all_y[below,0]+.5],
                                          bounds=bounds,lsq_solver="exact").x
                    if local_tilt is None:
                        tc=np.linalg.lstsq(np.vstack((x[ok],reg,sm)),np.vstack((all_y[ok,1:],np.zeros((len(reg)+len(sm),2)))),rcond=None)[0].T
                    else:
                        # Absolute tilt alone is confounded with common
                        # pressure and long dwell. Preserve independently
                        # observed incremental response of both trim axes.
                        ym=all_y[:,1:]-x[:,-2:]@local_tilt.T
                        common=np.linalg.lstsq(np.vstack((x[ok,:-2],reg[:,:-2],sm[:,:-2])),
                             np.vstack((ym[ok],np.zeros((len(reg)+len(sm),2)))),rcond=None)[0].T
                        tc=np.hstack((common,local_tilt))
                    coef=np.vstack((hc,tc))
                    m=metrics(x,all_y,ok,coef,limit)
                    score=m["rmse"][0]+4*sum(m["rmse"][1:])
                    if best is None or score<best[0]:best=(score,width,tau,frac,reversible,coef,m)
    _,width,tau,frac,reversible,coef,m=best
    return {"play_width_mbar":width,"fast_tau_s":tau,"slow_tau_s":20.,
            "slow_fraction":frac,"reversible_fraction":reversible,"coefficients":coef.tolist(),
            "training_metrics":m}


def fit(train, holdout, steps, extra_zero=(), loaded=None, loaded_steps=None, loaded_payload=83., extra_zero_steps=()):
    import numpy as np
    from dataclasses import replace
    zero_paths=[train,*extra_zero]
    all_paths=zero_paths+[holdout]+([loaded] if loaded else [])
    if len({identity(p)["sha256"] for p in all_paths})!=len(all_paths):
        raise ValueError("Training and holdout must be distinct captures")
    streams=[load_stream(p) for p in zero_paths]
    # Physical encoder travel is observed in the unloaded plateau. The
    # 83 kg pressure-ceiling run does not establish its own contact limit.
    limit=round(max(float(np.percentile(y[ok,0],99.9)) for _,_,y,ok in streams),2)
    probe=probe_response([steps,*extra_zero_steps])
    response=fit_response(streams,limit,contact_observed=True,local_tilt=probe)
    data=read_calibration(steps,Settings(),simulated=False,points=DEFAULT_POINTS,
                          axis_map="X,Y,Z",channel=0,lookup=interpolate_pressure)
    data["selected_seeds"]=data["seeds"]
    model={"schema":1,"knots_mbar":list(KNOTS),**response,
           "encoder_limit_mm":limit,"training":identity(train),
           "training_sessions":[identity(p) for p in zero_paths],"holdout":identity(holdout),
           "probe_sources":[identity(p) for p in [steps,*extra_zero_steps]],
           "probe_tilt_coefficients":probe.tolist() if probe is not None else None,
           "metrics_units":["mm","deg","deg"],"payload_kg":0,
           "fixture_source":identity(steps),"test_fixture":data,
           "notes":"Offline empirical commanded-pressure response; not a safety or D-to-P model. True lift beyond encoder contact is unknown."}
    if loaded is not None:
        if loaded_payload<=0 or not loaded_steps:raise ValueError("Loaded payload and steps required")
        measured=load_stream(loaded,loaded_payload)
        other=fit_response([measured],limit,local_tilt=probe_response([loaded_steps]))
        model["loaded_response"]={**other,"payload_kg":loaded_payload,
                                  "training":identity(loaded),
                                  "observed_max_height_mm":float(np.max(measured[2][measured[3],0]))}
        fixture=read_calibration(loaded_steps,replace(Settings(),payload=loaded_payload),
                                  simulated=False,points=DEFAULT_POINTS,axis_map="X,Y,Z",channel=0,lookup=interpolate_pressure)
        fixture["selected_seeds"]=fixture["seeds"]
        model["loaded_fixture"]=fixture
        model["loaded_fixture_source"]=identity(loaded_steps)
        model["loaded_response"]["runtime_training_metrics"]=runtime_metrics(loaded,model,loaded_payload)
        model["notes"]+=" Loaded fit has no independent loaded validation; interpolation is illustrative; outside measured payloads clamped."
    model["runtime_training_metrics"]=runtime_metrics(train,model)
    model["runtime_training_sessions"]=[{"source":identity(p),**runtime_metrics(p,model)} for p in zero_paths]
    model["runtime_holdout_metrics"]=runtime_metrics(holdout,model)
    model["holdout_metrics"]=model["runtime_holdout_metrics"]
    model["holdout_residual_curve"]=residual_curve(holdout,model)
    return model


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("train",type=Path);p.add_argument("holdout",type=Path)
    p.add_argument("steps",type=Path);p.add_argument("--output",type=Path,default=MODEL_PATH)
    p.add_argument("--extra-zero",type=Path,action="append",default=[])
    p.add_argument("--extra-zero-steps",type=Path,action="append",default=[])
    p.add_argument("--loaded",type=Path)
    p.add_argument("--loaded-steps",type=Path)
    p.add_argument("--loaded-payload",type=float,default=83.)
    a=p.parse_args()
    if a.train.resolve()==a.holdout.resolve():p.error("Use independent training and holdout captures")
    model=fit(a.train,a.holdout,a.steps,a.extra_zero,a.loaded,a.loaded_steps,a.loaded_payload,a.extra_zero_steps)
    a.output.write_text(json.dumps(model,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:model[k] for k in ("training_metrics","holdout_metrics","encoder_limit_mm","play_width_mbar","fast_tau_s","slow_fraction","reversible_fraction")},indent=2))

if __name__=="__main__":main()
