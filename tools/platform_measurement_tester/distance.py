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


def target_heights(high, low_step=5., mid_step=10., high_step=10., start=10.):
    """10–30, 30–100, 100+; never above the qualified height."""
    if not math.isfinite(high) or high < 10:
        raise ValueError("No qualified distance-sweep range above 10 mm")
    if not all(math.isfinite(x) and x>0 for x in (low_step,mid_step,high_step)):
        raise ValueError("Distance steps must be positive")
    if not math.isfinite(start) or not 10<=start<=high:
        raise ValueError(f"Start must be between 10 and {high:g} mm")
    result=[float(start)]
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
    # A narrow difference across a lagging ramp/settled boundary is
    # unreliable. Bound it by the neighbouring settled anchor gradient.
    local=(pb-pa)/(b-a)
    for (lo,u),(hi,v) in zip(anchors,anchors[1:]):
        if height<=hi:break
    gradient=(v[5]-u[5])/(hi-lo)
    if gradient<=0:raise ValueError("Non-increasing FL pressure in calibration")
    if height<anchors[0][0]:
        # Only use the first ascent for low-range response, never a
        # second ramp with different differential pressures.
        spans=[(q-p)/(y-x) for (p,x),(q,y) in zip(scout,scout[1:])
               if .5<x<y<=anchors[0][0] and y-x>.5 and q>p]
        if spans:
            from statistics import median
            gradient=median(spans)
    return max(1.,min(2*gradient,max(.5*gradient,local)))


def csv_number(r, name):
    try:
        value = float(r[name])
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"Missing or invalid {name} in levelling CSV") from None
    if not math.isfinite(value):
        raise ValueError(f"Non-finite {name} in levelling CSV")
    return value


def anchor_rejection(r, target_roll, target_pitch, ceiling):
    """Shared per-observation qualification for import and read-only review."""
    result = r.get("pressure_status", "").split(":")[0].split(" (")[0]
    if result not in ("preferred", "acceptable"):
        return "Result not qualified: " + (result or "missing status")
    if r.get("stable", "").lower() not in ("true", "1"):
        return "Measurement not stable"
    h = csv_number(r, "encoder_height_mm")
    if not 0 < h < ceiling or "unverified" in r.get("encoder_contact_status", ""):
        return "Outside recorded/allowed encoder contact range"
    if max(abs(csv_number(r, "roll_delta_deg") - target_roll),
           abs(csv_number(r, "pitch_delta_deg") - target_pitch)) > .200001:
        return "Outside relaxed inclination tolerance"
    return ""


def calibration_source_allowed(source, simulated):
    """Physical captures work in either mode; synthetic data never in live."""
    return source == "physical" or (simulated and source == "simulated")


def read_calibration(path, cfg, *, simulated, points, axis_map, channel, lookup, run_id=None):
    """Read qualified anchors from the selected (or latest recorded) four-point test.

    Only pressure_steps events are used (never ordinary stream samples).
    An incomplete run is valid when it has two distinct usable anchors.
    This function does not send any output or modify controller state.
    """
    import csv
    import json
    from pathlib import Path

    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r.get("pressure_mode") == "level"]
    levels = [r for r in rows if r.get("kind") == "level"]
    if run_id is None:
        if not levels:
            raise ValueError("No recorded levelling points found. Select pressure_steps.csv, not full.csv.")
        run = levels[-1].get("pressure_test_run", "")
    else:
        run = "" if str(run_id) == "legacy" else str(run_id)
    if run:
        rows = [r for r in rows if r.get("pressure_test_run") == run]
    else:
        rows = [r for r in rows if not r.get("pressure_test_run")]
        # Older captures have no run ID. Require an unambiguous single run.
        try:
            indices = [int(r["pressure_level"]) for r in rows if r.get("kind") == "level"]
        except (KeyError, TypeError, ValueError):
            raise ValueError("Older CSV is missing valid levelling point numbers.") from None
        if any(b <= a for a, b in zip(indices, indices[1:])):
            raise ValueError("Older CSV contains multiple levelling runs without run IDs; select one run's CSV.")
    levels = [r for r in rows if r.get("kind") == "level"]
    if not levels:
        raise ValueError("Selected run contains no recorded levelling points.")
    num = csv_number
    capture_source = levels[0].get("measurement_source")
    if not calibration_source_allowed(capture_source, simulated):
        raise ValueError("CSV sensor source is not permitted in this tester (physical vs twin); simulated data cannot drive the live platform.")

    # Check the entire selected run, including the endpoint metadata that
    # contributes to travel limits, not merely the accepted anchor rows.
    if any(r.get("measurement_source") != capture_source for r in rows):
        raise ValueError("Missing or mixed physical/simulated source in selected calibration run.")

    def check(r):
        if abs(num(r, "payload_kg") - cfg.payload) > .001:
            raise ValueError(f"CSV payload is {num(r, 'payload_kg'):g} kg; set Payload to that value only if the actual load matches.")
        if r.get("reference") != "FL" or num(r, "encoder_sign") != -1:
            raise ValueError("CSV must contain inverted FL encoder measurements.")
        if int(num(r, "encoder_channel")) != channel or r.get("axis_map") != axis_map:
            raise ValueError("CSV encoder channel/IMU axis mapping differs from Setup.")
        for key, value in (("level_target_roll_deg", cfg.target_roll),
                           ("level_target_pitch_deg", cfg.target_pitch)):
            if abs(num(r, key) - value) > .001:
                raise ValueError("CSV level reference differs from Test parameters.")
        if r.get("geometry"):
            try:
                geo = {k: tuple(map(float, v)) for k, v in json.loads(r["geometry"]).items()}
            except (ValueError, TypeError, AttributeError):
                raise ValueError("Invalid geometry in CSV") from None
            if points is None or geo != {k: tuple(v) for k, v in points.items()}:
                raise ValueError("CSV measurement geometry differs from Setup.")

    for r in levels:
        check(r)

    # The settled endpoint from the selected run may be present even if
    # the fourth point failed. Respect both recorded and current limits.
    endpoint_rows = [r for r in rows if r.get("contact_endpoint_mm")]
    end = num(endpoint_rows[-1], "contact_endpoint_mm") if endpoint_rows else None
    reason = endpoint_rows[-1].get("contact_endpoint_reason", "") if endpoint_rows else ""
    recorded_ceilings = [num(r, "contact_range_ceiling_mm") for r in
                         (endpoint_rows or levels) if r.get("contact_range_ceiling_mm")]
    ceiling = min([cfg.approx_end - cfg.margin] + recorded_ceilings +
                  ([end - cfg.margin] if end is not None else []))
    anchors = []
    confirmed=set()
    estimates=[]
    for r in levels+[r for r in rows if r.get("kind")=="level_result"]:
        initial=r["kind"]=="level_result"
        point=int(num(r,"pressure_level"))
        if point not in (1,2,3,4):raise ValueError("Invalid calibration point number")
        if initial and point in confirmed:continue
        if anchor_rejection(r, cfg.target_roll, cfg.target_pitch, ceiling):
            continue
        h = num(r, "encoder_height_mm")
        words = tuple(num(r, f"command_mbar_{i}") for i in range(6))
        if any(not 0 <= v <= cfg.ceiling or not v.is_integer() for v in words):
            raise ValueError("CSV anchor pressure exceeds current bounds or is not an integer mbar.")
        check(r)
        if initial:
            if r.get("encoder_contact_status")=="within configured range" and words[5]>0:
                estimates.append((point,h,tuple(map(int,words))))
        else:
            if point in confirmed:raise ValueError("Duplicate recorded calibration point")
            confirmed.add(point)
            anchors.append((h, tuple(map(int, words))))
    anchors.sort()
    if len(anchors) < 2 or any(b[0] <= a[0] + .5 for a, b in zip(anchors, anchors[1:])):
        raise ValueError(f"Selected run has {len(anchors)} usable anchors; need at least two distinct qualified heights.")
    if any(b[1][5]<=a[1][5] for a,b in zip(anchors,anchors[1:])):
        raise ValueError("Non-increasing FL pressure in recorded calibration")
    target_heights(min(anchors[-1][0], ceiling-1))
    # Never substitute an earlier observation for a final measurement.
    # Offer only distinct, monotonic provisional lookup knots.
    seeds=list(anchors)
    for point,h,w in estimates:
        if sum(t[0]==point for t in estimates)!=1:continue
        candidate=sorted(seeds+[(h,w)])
        if all(b[0]>a[0]+.5 and b[1][5]>a[1][5] for a,b in zip(candidate,candidate[1:])):
            seeds=candidate

    # Reconstruct the ascending low-height discovery lookup, as in the
    # in-session calibration. Use actual sent FL pressure, not readback.
    h0, w0 = anchors[0]
    p0 = w0[5]
    by_pressure = {0: 0.}
    # v18 discovery is a separate complete scan, with stationary checkpoint
    # knots. Its faster ramp rows are provisional and must not be treated
    # as static pressure/height readings. v19 instead uses a continuous
    # slow low-range scan: its ascending ramp rows are provisional seeds,
    # reconstructed exactly as in-session. Older captures remain supported.
    stationary_scan=any(r.get("kind")=="scout_min" for r in rows)
    candidates=[]
    for r in rows:
        if r.get("kind") in ("level","level_result"):break
        if r.get("kind") not in ("scout_ramp", "scout") or r.get("pressure_direction") != "up":
            continue
        p = num(r, "command_mbar_5")
        h = num(r, "encoder_height_mm")
        if 0 < p < p0 and 0 <= h < h0-.05 and p.is_integer():
            check(r)
            candidates.append((int(p),h,r.get("kind")))
    if stationary_scan:
        # Use the same stationary knots and final pre-onset deadband
        # observation as the controller's in-session lookup.
        first=min((p for p,h,k in candidates if k=="scout"),default=p0)
        deadband=[(p,h) for p,h,k in candidates if k=="scout_ramp" and p<first and h<=.5]
        if deadband:
            p,h=deadband[-1];by_pressure[p]=h
        for p,h,k in candidates:
            if k=="scout":by_pressure[p]=h
    else:
        for p,h,k in candidates:by_pressure[p]=h
    if p0 <= 0:
        raise ValueError("First qualified anchor has no FL pressure.")
    # Some compact/older exports have no low ramp rows. The zero/first
    # point pair still gives a rough seed; feedback corrects it as usual.
    provisional = len(by_pressure) == 1 and h0 > 10
    by_pressure[p0] = h0
    scout = sorted(by_pressure.items())
    lookup(scout, h0)
    source = f"{Path(path).parent.name}/{Path(path).name} (run {run or 'legacy'})"
    # Retain the deadband; remove moving overshoot above the lowest knot.
    first,words=seeds[0]
    cleaned=[(q,h) for q,h in scout if q<words[5] and h<first-.05]+[(words[5],first)]
    return dict(anchors=anchors, seeds=seeds, seed_scout=cleaned, scout=scout, ceiling=ceiling, end=end,
                reason=reason, run=run or "legacy", source=source, provisional=provisional,
                payload=cfg.payload, utc=rows[0].get("utc", ""), measurement_source=capture_source)
