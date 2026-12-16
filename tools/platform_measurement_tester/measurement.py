"""Pure geometry, datum handling, stationary-window statistics and validation."""
from collections import deque
from dataclasses import dataclass
import math
import statistics

POINTS = ("FL", "FR", "RC")
FRESH_S = 0.75
SKEW_S = 0.25


def axis_mapping(text):
    """Signed sensor axes giving platform X,Y,Z; require a proper rotation."""
    axes = [v.strip().upper() for v in text.split(",")]
    if len(axes) != 3:
        raise ValueError("Enter three signed axes, e.g. X,Y,Z or Y,-X,Z")
    idx = []
    signs = []
    for a in axes:
        b = a.lstrip("+-")
        if b not in ("X", "Y", "Z") or a not in (b, "+"+b, "-"+b):
            raise ValueError("Invalid sensor axis")
        idx.append("XYZ".index(b))
        signs.append(-1 if a.startswith("-") else 1)
    if len(set(idx)) != 3:
        raise ValueError("Each sensor axis must occur exactly once")
    inversions = sum(idx[i] > idx[j] for i in range(3) for j in range(i+1, 3))
    if (-1)**inversions * math.prod(signs) != 1:
        raise ValueError("Axis mapping must be right-handed")
    return tuple(zip(idx, signs))


def unit(v):
    n = math.sqrt(sum(x*x for x in v))
    if n < 1e-9:
        raise ValueError("Invalid attitude vector")
    return tuple(x/n for x in v)


def gravity_up(angles, mapping):
    """Components of world vertical in platform body axes, ZYX Euler convention."""
    r, p = map(math.radians, angles[:2])
    v = (-math.sin(p), math.cos(p)*math.sin(r), math.cos(p)*math.cos(r))
    return tuple(v[i]*s for i, s in mapping)


def tilt(v):
    """Roll/pitch in our +X forward,+Y left,+Z up convention."""
    x, y, z = unit(v)
    return (math.degrees(math.atan2(y, z)),
            math.degrees(math.atan2(-x, math.hypot(y, z))))


def geometry(rows):
    if set(rows) != set(POINTS):
        raise ValueError("Geometry requires FL, FR and RC")
    result = {p: tuple(float(v) for v in rows[p]) for p in POINTS}
    if any(len(v)!=3 or not all(math.isfinite(x) for x in v) for v in result.values()):
        raise ValueError("Each position needs finite X,Y,Z coordinates (mm)")
    a, b, c = (result[p] for p in POINTS)
    cross = (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    if abs(cross) < 1:
        raise ValueError("The three measurement points must not be collinear")
    return result


def predict(height, reference, points, up, zero_up):
    """Lift from parked datum at known rigid-body points, not an absolute gap."""
    ref = points[reference]
    dg = [a-b for a,b in zip(unit(up),unit(zero_up))]
    return {p: height + sum(d*(x-y) for d,x,y in zip(dg, xyz, ref))
            for p,xyz in points.items()}


def circular_difference(a, b):
    return (a-b+180)%360-180


@dataclass(frozen=True)
class Timed:
    time: float
    value: object


class History:
    def __init__(self, maxlen=4096):
        self.data = deque(maxlen=maxlen)
        # A host clock may give multiple distinct observations the same
        # timestamp. Track their arrival identity separately from freshness.
        self.sequence = 0

    def add(self, t, value):
        self.data.append(Timed(t, value))
        self.sequence += 1

    def clear(self):
        self.data.clear()

    def latest(self, now, freshness=FRESH_S):
        if self.data and 0 <= now-self.data[-1].time <= freshness:
            return self.data[-1]
        return None

    def rate(self, now):
        recent = [s.time for s in self.data if now-2 <= s.time <= now]
        if len(recent)<2 or recent[-1] == recent[0]:
            return 0.0
        return (len(recent)-1)/(recent[-1]-recent[0])

    def window(self, now, seconds, end=None):
        """Require genuine time coverage, fresh endpoint and no large gaps."""
        end = now if end is None else end
        if now-end > FRESH_S or seconds <= 0:
            return []
        start = end-seconds
        samples = [s for s in self.data if start <= s.time <= end]
        tol = min(0.25, seconds*0.25)
        if (len(samples)<3 or samples[0].time-start > tol
                or end-samples[-1].time > tol
                or any(b.time-a.time > FRESH_S for a,b in zip(samples,samples[1:]))):
            return []
        return samples


def mean_vectors(vectors):
    return unit(tuple(statistics.fmean(v[i] for v in vectors) for i in range(3)))


def encoder_window(samples, channel):
    vals = [s.value.positions[channel] for s in samples]
    return statistics.fmean(vals), max(vals)-min(vals)


def attitude_window(samples, mapping):
    vectors = [gravity_up(s.value, mapping) for s in samples]
    avg = mean_vectors(vectors)
    centre = tilt(avg)
    # peak-to-peak variation around mean, preserving wrap at +/-180
    values = [tilt(v) for v in vectors]
    span = max(max(circular_difference(v[i],centre[i]) for v in values) -
               min(circular_difference(v[i],centre[i]) for v in values)
               for i in range(2))
    return avg, span


def grade(error):
    return "Preferred <=1 mm" if abs(error)<=1 else ("Acceptable <=2 mm" if abs(error)<=2 else "Investigate >2 mm")


def comparison(baseline, check):
    """Compare a prior prediction to an independent measurement at another point."""
    if baseline["reference"] == check["reference"]:
        raise ValueError("Check must be measured at a different location")
    if baseline["geometry"] != check["geometry"]:
        raise ValueError("Geometry differs from reference capture")
    if baseline["axis_map"] != check["axis_map"]:
        raise ValueError("IMU mapping differs from reference capture")
    if any(abs(circular_difference(float(baseline[k]),float(check[k]))) > 0.10
           for k in ("roll_deg", "pitch_deg", "zero_roll_deg", "zero_pitch_deg")):
        raise ValueError("Inclination differs by >0.10 deg; pose/datum not comparable")
    predicted = float(baseline["height_"+check["reference"]+"_mm"])
    actual = float(check["encoder_height_mm"])
    err = actual-predicted
    return predicted, err, grade(err)
