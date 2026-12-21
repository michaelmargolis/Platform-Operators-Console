"""Read-only POC D-to-P validation planning; no networking or Qt."""
import csv
from dataclasses import dataclass
import hashlib
import io
import math
from pathlib import Path
import tempfile

from .distance import target_heights
from .pressure import MAX_MBAR

TARE_KG = 40.
CLEARANCE_MM = 15.5


@dataclass(frozen=True)
class Point:
    height: float
    direction: str
    compressions: tuple
    words: tuple


@dataclass(frozen=True)
class Table:
    path: str
    sha256: str
    loads: tuple
    raw: bytes

    @property
    def name(self):
        return Path(self.path).name


@dataclass(frozen=True)
class Plan:
    table: Table
    geometry: str
    payload: float
    equivalent_load: float
    stop_height: float
    contact_ceiling: float
    points: tuple
    ceiling: int


def read_table(path):
    """Validate both old and new formats before letting the POC loader read."""
    p = Path(path).resolve()
    raw = p.read_bytes()
    if len(raw) > 2_000_000:
        raise ValueError("D-to-P file is unexpectedly large")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    header = next((i for i,r in enumerate(rows) if r and r[0] == "# weights"), None)
    if header is None:
        raise ValueError("Expected a D-to-P CSV with a # weights header, not pressure_steps.csv")
    fields = rows[header][1:]
    while fields and fields[-1] == "":
        fields.pop()
    try:
        loads = tuple(int(x) for x in fields)
    except ValueError:
        raise ValueError("D-to-P weights must be integer kg per muscle") from None
    if not loads or loads[0] < 0 or any(a >= b for a,b in zip(loads,loads[1:])):
        raise ValueError("D-to-P weights must be nonnegative and strictly increasing")
    body = [r for r in rows[header+1:] if r]
    if len(body) != 2*len(loads) or any(len(r) != 251 for r in body):
        raise ValueError("Expected two 251-value contraction rows per weight (up, then down)")
    try:
        values = [[float(x) for x in r] for r in body]
    except ValueError:
        raise ValueError("D-to-P pressure values must be numeric") from None
    if any(not math.isfinite(x) or not 0 <= x <= MAX_MBAR for r in values for x in r):
        raise ValueError("D-to-P pressure values must be finite and within 0–6000 mbar")
    if any(r[0] != 0 for r in values):
        raise ValueError("D-to-P zero-contraction entries must be zero")
    if any(b<a for row in values for a,b in zip(row,row[1:])):
        raise ValueError("Pressure rows must be nondecreasing with contraction")
    if any(d>u for up,down in zip(values[:len(loads)],values[len(loads):]) for u,d in zip(up,down)):
        raise ValueError("Descending pressure must not exceed ascending at the same contraction")
    # Legacy table is not monotone across loads at every compression. Do not
    # reject it solely for this reason; preview checks the actual requested
    # vectors and reports saturation instead of silently clipping commands.
    return Table(str(p),hashlib.sha256(raw).hexdigest(),loads,raw)


def _poc_modules(offline):
    try:
        from kinematics.cfg_SuspendedPlatformMdx import PlatformConfig
        from kinematics.kinematics_V3 import Kinematics, PlatformParams
        from output.d_to_p import DistanceToPressure
    except ImportError as ex:
        if not offline:
            raise ValueError("D-to-P live validation requires the complete POC checkout and NumPy") from ex
        from .dtop_reference.cfg_SuspendedPlatformMdx import PlatformConfig
        from .dtop_reference.kinematics_V3 import Kinematics, PlatformParams
        from .dtop_reference.d_to_p import DistanceToPressure
        return PlatformConfig,Kinematics,PlatformParams,DistanceToPressure,"POC v258 snapshot (offline only)"
    return PlatformConfig,Kinematics,PlatformParams,DistanceToPressure,"Installed POC geometry / D-to-P loader"


def make_plan(table, cfg, start, end, stop, include_clearance=True, *,
              offline=False, observed_ceiling=None):
    """Plan independent direct branches using the same lookup as POC.

    stop is an operator-approved actual-lift limit, distinct from target end.
    No unbounded extrapolation of physical range or saturation is performed.
    """
    if not all(math.isfinite(v) for v in (start,end,stop)) or not 10 <= start < end < stop:
        raise ValueError("Require 10 mm ≤ start < end < actual-lift stop")
    contact = cfg.approx_end-cfg.margin
    if observed_ceiling is not None:
        contact = min(contact,observed_ceiling)
    if stop > contact:
        raise ValueError(f"Actual-lift stop must be at or below the {contact:g} mm contact-limit margin")
    PlatformConfig,Kinematics,PlatformParams,DistanceToPressure,source = _poc_modules(offline)
    pc=PlatformConfig()
    if pc.UNLOADED_PLATFORM_WEIGHT != TARE_KG or pc.MUSCLE_MAX_LENGTH != 1000 or pc.MUSCLE_LENGTH_RANGE != 250:
        raise ValueError("Installed Ground-Loading geometry/tare differs from the experimental table convention")
    k=Kinematics()
    k.set_geometry(pc.base_coords,pc.platform_coords,PlatformParams(pc.MUSCLE_MIN_LENGTH,pc.MUSCLE_MAX_LENGTH,
                   pc.FIXED_HARDWARE_LENGTH,pc.LIMITS_1DOF_TRANFORM),pc.PLATFORM_CLEARANCE_OFFSET,pc.MUSCLE_EXTENSION_RESERVE)
    lookup=DistanceToPressure(251,pc.MUSCLE_MAX_LENGTH)
    # Use immutable bytes that were validated and hashed; avoid loading a
    # different file revision between preview and start.
    with tempfile.TemporaryDirectory() as d:
        copy=Path(d)/"table.csv"
        copy.write_text(table.raw.decode("utf-8-sig"),encoding="utf-8")
        if not lookup.load_data(str(copy)):
            raise ValueError("POC D-to-P loader rejected the file")
    load=(cfg.payload+TARE_KG)/6
    lookup.set_load(load)
    hs=target_heights(end,cfg.distance_low_step,cfg.distance_mid_step,cfg.distance_high_step,start)
    if include_clearance and start <= CLEARANCE_MM <= end:
        hs=sorted(set(hs+[CLEARANCE_MM]))
    points=[]
    for direction, heights in (("up",hs),("down",list(reversed(hs[:-1])))):
        for h in heights:
            # Same level-pose datum as the experimental fit: clearance
            # measured from parked floor, not checker-plate top. POC IK
            # uses a neutral-relative translation.
            z=pc.FLOOR_Z-pc.PLATFORM_UNDERSIDE_Z+h
            lengths=k.muscle_lengths([0,0,z-k.PLATFORM_MID_HEIGHT,0,0,0])
            cs=tuple(int(pc.MUSCLE_MAX_LENGTH-v) for v in lengths)
            if any(c<0 or c>250 for c in cs):
                raise ValueError(f"Height {h:g} mm exceeds muscle geometry range")
            # Explicit branch: fresh lookup, no previous-point trim or
            # runtime reversal blend; exactly POC interpolation and rounding.
            words=tuple(int(round(x)) for x in (lookup.d_to_p_up if direction=="up" else lookup.d_to_p_down)[list(cs)])
            if any(v>=cfg.ceiling for v in words):
                raise ValueError(f"{direction} {h:g} mm reaches pressure ceiling ({max(words)} mbar); reduce end height or review table")
            points.append(Point(h,direction,cs,words))
    for a,b in zip(points,points[1:]):
        if b.direction=="up" and any(y<x for x,y in zip(a.words,b.words)):
            raise ValueError("Calculated ascending vector decreases; review geometry/table")
        if b.direction=="down" and any(y>x for x,y in zip(a.words,b.words)):
            raise ValueError("Calculated descending vector increases; review geometry/table")
    return Plan(table,source,cfg.payload,load,stop,contact,tuple(points),cfg.ceiling)
