"""Offline refit of the example plant from two raw physical full.csv logs.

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


def load_stream(path):
    import numpy as np
    rows={}
    with open(path,newline="",encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if (r.get("kind")!="stream" or r.get("measurement_source")!="physical"
                or r.get("reference")!="FL" or r.get("encoder_sign")!="-1"
                or r.get("payload_kg") not in ("0","0.0") or r.get("axis_map")!="X,Y,Z"):
                continue
            try:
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


def runtime_replay(path,model):
    """Evaluate the actual runtime plant, including rounding/contact/venting."""
    import numpy as np
    t,w,y,ok=load_stream(path)
    plant=RealisticPlant(model=model)
    pred=[]
    for now,words in zip(t,w):
        o=plant.advance(words,float(now))
        pred.append((o.height,o.roll,o.pitch))
    return y,np.asarray(pred),ok

def runtime_metrics(path,model):
    import numpy as np
    y,pred,ok=runtime_replay(path,model)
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


def fit(train, holdout, steps):
    import numpy as np
    from scipy.optimize import lsq_linear
    _,w,y,ok=load_stream(train); _,wh,yh,okh=load_stream(holdout)
    limit=float(np.percentile(y[ok,0],99.9))
    limit=round(limit,2)
    # Fit below the observed plateau; above it the actual height is unknown.
    usable=ok & (y[:,0]<limit-2)
    best=None
    for width in (0,100,250,400,600):
        for tau in (.4,1.2,2.5,4.):
            for frac in (.0,.15,.3):
                for reversible in (.25,.5,.75):
                    x=design(w,width,tau,20.,frac,reversible)
                    n=x.shape[1]
                    # Weak ridge regularization, and nonnegative common height slopes.
                    reg=np.eye(n)*.3
                    # Suppress unobservable extrapolation at segment boundaries via
                    # a neighbouring-slope penalty. Do not constrain tilt signs.
                    sm=np.zeros((n-3,n))
                    for j in range(n-3):sm[j,j]=.8;sm[j,j+1]=-.8
                    xh=np.vstack((x[usable],reg,sm))
                    yh0=np.r_[y[usable,0],np.zeros(len(reg)+len(sm))]
                    bounds=(np.r_[np.zeros(n-2),[-np.inf]*2],np.full(n,np.inf))
                    hc=lsq_linear(xh,yh0,bounds=bounds,lsq_solver="exact").x
                    tc=np.linalg.lstsq(np.vstack((x[ok],reg,sm)),np.vstack((y[ok,1:],np.zeros((len(reg)+len(sm),2)))),rcond=None)[0].T
                    coef=np.vstack((hc,tc))
                    m=metrics(x,y,ok,coef,limit)
                    score=m["rmse"][0]+4*sum(m["rmse"][1:])
                    if best is None or score<best[0]:best=(score,width,tau,frac,reversible,coef,m)
    _,width,tau,frac,reversible,coef,m=best
    xh=design(wh,width,tau,20.,frac,reversible)
    # Only recorded physical data is used here. The fixture is solely for
    # headless offline regression; GUI source matching is unchanged.
    data=read_calibration(steps,Settings(),simulated=False,points=DEFAULT_POINTS,
                          axis_map="X,Y,Z",channel=0,lookup=interpolate_pressure)
    data["selected_seeds"]=data["seeds"]
    def identity(path):
        p=Path(path);return {"file":str(p.parent.name+"/"+p.name),"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
    model={"schema":1,"knots_mbar":list(KNOTS),"play_width_mbar":width,
            "fast_tau_s":tau,"slow_tau_s":20.,"slow_fraction":frac,"reversible_fraction":reversible,
            "encoder_limit_mm":limit,"coefficients":coef.tolist(),
            "training":identity(train),"holdout":identity(holdout),
            "training_metrics":m,"holdout_metrics":metrics(xh,yh,okh,coef,limit),
            "metrics_units":["mm","deg","deg"],"payload_kg":0,
            "fixture_source":identity(steps),"test_fixture":data,
            "notes":"Empirical fit of unloaded commanded pressure, not measured pressure. Above contact loss actual height is unobserved. Other loads and stress scenarios are illustrative only."}
    model["runtime_training_metrics"]=runtime_metrics(train,model)
    model["runtime_holdout_metrics"]=runtime_metrics(holdout,model)
    model["holdout_residual_curve"]=residual_curve(holdout,model)
    return model


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("train",type=Path);p.add_argument("holdout",type=Path)
    p.add_argument("steps",type=Path);p.add_argument("--output",type=Path,default=MODEL_PATH)
    a=p.parse_args()
    if a.train.resolve()==a.holdout.resolve():p.error("Use independent training and holdout captures")
    model=fit(a.train,a.holdout,a.steps)
    a.output.write_text(json.dumps(model,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:model[k] for k in ("training_metrics","holdout_metrics","encoder_limit_mm","play_width_mbar","fast_tau_s","slow_fraction","reversible_fraction")},indent=2))

if __name__=="__main__":main()
