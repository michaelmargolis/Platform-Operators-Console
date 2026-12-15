"""Bounded distance-sweep target generation and calibration interpolation.

The result is a static pressure seed, not a calibrated D-to-P model. No output.
"""
import math
from .measurement import axis_mapping, gravity_up, predict

DEFAULT_POINTS = {"FL": (0., 400., 0.), "FR": (0., -400., 0.), "RC": (-1100., 0., 0.)}
MAPPING = axis_mapping("X,Y,Z")


def level_span(roll, pitch, points, target_roll=0., target_pitch=0.):
    """Estimated max-min lift relative to the requested inclination reference.

    Roll and pitch are relative to the parked datum. This is a geometric
    estimate, not independent verification of absolute floor clearance.
    """
    up = gravity_up((roll,pitch,0),MAPPING)
    ref = gravity_up((target_roll,target_pitch,0),MAPPING)
    heights = predict(0., "FL", points, up, ref)
    return max(heights.values())-min(heights.values())


def target_heights(high, low_step=5., mid_step=10., high_step=10.):
    """10–30, 30–100, 100+; never above the qualified height."""
    if not math.isfinite(high) or high < 10:
        raise ValueError("No qualified distance-sweep range above 10 mm")
    if not all(math.isfinite(x) and x>0 for x in (low_step,mid_step,high_step)):
        raise ValueError("Distance steps must be positive")
    result=[10.]
    for end,step in ((30.,low_step),(100.,mid_step),(high,high_step)):
        stop=min(end,high)
        while result[-1]+step < stop-1e-7:
            result.append(result[-1]+step)
        if stop-result[-1]>.001:
            result.append(stop)
        if stop>=high:
            break
    return result


def calibration_seed(anchors, scout, height, lookup, ceiling, fl=5):
    """Interpolate all six pressure words between qualified measured heights.

    Below the first anchor use the ascending scout's measured common pressure,
    plus a ramp from zero differential trim at parked height to the first
    anchor's corrections. The seed is subsequently checked with real feedback.
    """
    if len(anchors)<2 or not 0 < height <= anchors[-1][0]+1e-6:
        raise ValueError("Height outside qualified calibration")
    h0,w0=anchors[0]
    if height < h0:
        p=lookup(scout,height)
        # The scout interpolates common pressure. Blend the first anchor's
        # entire correction, including any offset on the FL channel.
        p0=lookup(scout,h0)
        vals=[p+(v-p0)*height/h0 for v in w0]
    else:
        for (a,u),(b,v) in zip(anchors,anchors[1:]):
            if a-1e-6<=height<=b+1e-6:
                f=min(1.,max(0.,(height-a)/(b-a)))
                vals=[x+(y-x)*f for x,y in zip(u,v)]
                break
        else:
            raise ValueError("Calibration does not bracket target")
    # Bound the seed. Any subsequent adjustments are individually checked
    # against both these seed words and the configured ceiling.
    return tuple(max(0,min(ceiling,int(round(x)))) for x in vals)


def pressure_slope(anchors,scout,height,lookup,ceiling):
    """Local positive FL pressure/height slope for a bounded correction."""
    high=anchors[-1][0]
    a=max(.1,height-2.)
    b=min(high,height+2.)
    if b<=a:
        raise ValueError("Insufficient range for local pressure slope")
    pa=calibration_seed(anchors,scout,a,lookup,ceiling)[5]
    pb=calibration_seed(anchors,scout,b,lookup,ceiling)[5]
    return max(1.,(pb-pa)/(b-a))
