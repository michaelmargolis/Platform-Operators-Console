"""Read-only review of saved four-point calibration event CSVs.

Recorded point qualification is distinct from compatibility with a current
tester configuration. The existing distance importer remains authoritative
for activation. Nothing in this module communicates with the platform.
"""
import csv
from dataclasses import dataclass
import math
from pathlib import Path
from statistics import median

from .distance import anchor_rejection, csv_number

PT = ("FL", "FR", "RC")


def default_capture_dir():
    """The enclosing checkout is <root>/tools/platform_measurement_tester."""
    captures = Path(__file__).resolve().parents[2] / "captures"
    return captures if captures.is_dir() else Path.cwd()


def optional_number(row, key):
    try:
        return csv_number(row, key)
    except ValueError:
        return None


def fmt(value, digits=1):
    return "—" if value is None else f"{value:.{digits}f}"


def read_rows(path):
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        return [{k: v or "" for k,v in r.items() if k is not None} for r in csv.DictReader(f)]


def export_stem(session_name, rows):
    """Retain the unique recovery ID and append actual recorded metadata."""
    modes = {"level": "4point", "distance": "distance", "sweep": "pressure",
             "range": "range", "manual": "manual"}
    relevant = [r for r in rows if r.get("pressure_mode") in modes]
    if not relevant:
        return session_name
    loads = {optional_number(r, "payload_kg") for r in relevant}
    load = next(iter(loads)) if len(loads) == 1 else None
    label = f"{load:g}kg" if load is not None else "mixed-load" if len(loads)>1 else "unknown-load"
    types = list(dict.fromkeys(modes[r["pressure_mode"]] for r in relevant))
    return session_name + "_" + label + "_" + "_".join(types)


@dataclass
class PointReview:
    index: int
    row: dict
    state: str
    detail: str
    qualified: bool = False
    recorded: bool = False

    @property
    def height(self):
        return optional_number(self.row, "encoder_height_mm")


@dataclass
class RunReview:
    path: Path
    run: str
    utc: str
    payload: float | None
    source: str
    output: str
    endpoint: float | None
    endpoint_reason: str
    ceiling: float | None
    points: list
    warnings: list
    blocked: list

    @property
    def qualified(self):
        return sum(p.qualified for p in self.points)

    @property
    def recorded(self):
        return sum(p.recorded for p in self.points)

    @property
    def high(self):
        return max((p.height for p in self.points if p.qualified), default=None)

    @property
    def status(self):
        if self.blocked:
            return "Not usable"
        return "Complete" if self.qualified == 4 else "Partial"


def _point_index(row):
    value = optional_number(row, "pressure_level")
    return int(value) if value in (1., 2., 3., 4.) else None


def _inspect(path, run, rows):
    warnings, blocked = [], []
    payloads = {optional_number(r, "payload_kg") for r in rows}
    payload = next(iter(payloads)) if len(payloads) == 1 else None
    if payload is None or payload < 0:
        blocked.append("Missing, inconsistent or invalid payload in this run.")
    sources = {r.get("measurement_source", "") for r in rows}
    source = next(iter(sources)) if len(sources) == 1 else "mixed"
    if source not in ("physical", "simulated"):
        blocked.append("Missing or inconsistent physical/simulated source.")
    output = ", ".join(sorted({r.get("output_mode", "") for r in rows} - {""}))
    endpoints = [r for r in rows if r.get("contact_endpoint_mm")]
    endpoint = optional_number(endpoints[-1], "contact_endpoint_mm") if endpoints else None
    reason = endpoints[-1].get("contact_endpoint_reason", "") if endpoints else ""
    ceilings = [optional_number(r, "contact_range_ceiling_mm") for r in (endpoints or rows)]
    ceiling = min((c for c in ceilings if c is not None), default=None)
    if ceiling is None:
        warnings.append("Recorded contact ceiling unavailable; current bounds will be checked on activation.")
    if reason:
        warnings.append("Range discovery: " + reason + ".")
    refs = {(optional_number(r, "level_target_roll_deg"), optional_number(r, "level_target_pitch_deg"))
            for r in rows}
    target = next(iter(refs)) if len(refs) == 1 else (None, None)
    if None in target:
        blocked.append("Missing or inconsistent levelling reference.")
    levels = [r for r in rows if r.get("kind") == "level"]
    if any(_point_index(r) is None for r in levels):
        blocked.append("Invalid recorded point number.")
    if run == "legacy" and any(b <= a for a,b in zip(
            [_point_index(r) or 0 for r in levels], [_point_index(r) or 0 for r in levels][1:])):
        blocked.append("Multiple/ambiguous legacy levelling runs without run IDs.")

    points = []
    for i in range(1, 5):
        events = [r for r in rows if _point_index(r) == i]
        final = [r for r in events if r.get("kind") == "level"]
        initial = [r for r in events if r.get("kind") == "level_result"]
        failures = [r for r in events if r.get("kind") in ("fault", "hold", "manual_drift")]
        row = (final or initial or failures or events or [{}])[-1]
        qualified = False
        if len(final) > 1:
            state, detail = "Invalid", "Duplicate recorded point"
            blocked.append(f"Point {i}: duplicate final records.")
        elif final or initial:
            try:
                if None in target:
                    raise ValueError("Missing or inconsistent levelling reference")
                detail = anchor_rejection(row, *target, ceiling if ceiling is not None else math.inf)
                if not detail:
                    words = [csv_number(row, f"command_mbar_{j}") for j in range(6)]
                    if any(not 0 <= v <= 6000 or not v.is_integer() for v in words):
                        detail = "Invalid commanded pressure (integer 0–6000 mbar required)"
                    elif row.get("reference") != "FL" or optional_number(row, "encoder_sign") != -1:
                        detail = "Not an inverted FL encoder measurement"
                if detail:
                    state = "Rejected"
                elif final:
                    qualified = True
                    state = row["pressure_status"].split(":")[0].split(" (")[0].capitalize()
                    detail = row.get("pressure_status", "")
                elif row.get("encoder_contact_status") == "within configured range" and words[5] > 0:
                    state, detail = "Provisional", "Initial settled result only; not a confirmed anchor"
                else:
                    state, detail = "Rejected", "Unconfirmed encoder contact or FL pressure"
            except ValueError as ex:
                state, detail = "Invalid", str(ex)
        elif failures:
            state, detail = "Incomplete", row.get("pressure_status", "No final reading")
        else:
            state, detail = "Pending", "No recorded result"
        if row.get("pressure_result_reason"):
            detail += "; " + row["pressure_result_reason"]
        points.append(PointReview(i,row,state,detail,qualified,bool(final)))

    good = sorted((p for p in points if p.qualified), key=lambda p: p.height)
    if len(good) < 2:
        blocked.append("At least two distinct qualified recorded heights are required for a distance sweep.")
    elif any(b.height <= a.height+.5 or csv_number(b.row,"command_mbar_5") <= csv_number(a.row,"command_mbar_5")
             for a,b in zip(good,good[1:])):
        blocked.append("Qualified heights are not distinct or FL pressure is not increasing.")
    # Flag inconsistent manual datum estimates for human review, never silently
    # correct the measurement or change the qualification rules.
    for pt in PT:
        pairs=[]
        for p in good:
            manual = optional_number(p.row, f"manual_{pt}_top_mm")
            lift = p.height if pt == "FL" else optional_number(p.row, f"height_{pt}_mm")
            if manual is not None and lift is not None:
                pairs.append((p.index, manual-lift))
        if len(pairs) >= 3:
            centre = median(v for _,v in pairs)
            for i,v in pairs:
                if abs(v-centre)>5:
                    warnings.append(f"Point {i} {pt}: manual top-minus-lift datum differs by {abs(v-centre):.1f} mm from run median; verify entry/datum.")
    return RunReview(Path(path).resolve(),run,rows[0].get("utc",""),payload,source,output,
                     endpoint,reason,ceiling,points,warnings,blocked)


def inspect_csv(path):
    # Stream and snapshot rows cannot masquerade as test events. Include
    # discovery-only/aborted runs so the operator can see zero valid points.
    rows = [r for r in read_rows(path) if r.get("pressure_mode") == "level"
            and r.get("kind") not in ("", None, "stream", "sample", "snapshot", "reading", "reference", "check")]
    grouped = {}
    for r in rows:
        grouped.setdefault(r.get("pressure_test_run") or "legacy", []).append(r)
    if not grouped:
        raise ValueError("No four-point events. Select a calibration pressure-event CSV, not a full stream or snapshots.")
    return [_inspect(path, run, group) for run,group in grouped.items()]


def _is_event_csv(path):
    """Identify tester event exports by content, not filename.

    Inspect only the header and first data record: tester full streams and
    snapshots contain only their respective row kinds. Do not read their
    potentially large contents while browsing. Empty/unrelated CSVs are ignored.
    """
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not {"kind", "pressure_mode"}.issubset(reader.fieldnames or []):
            return False
        row = next(reader, {})
        return row.get("kind") not in (
            "", None, "stream", "sample", "snapshot", "reading", "reference", "check")


def scan_saved_runs(directory):
    """Search all CSV names in the capture tree, skipping non-event files."""
    runs, errors = [], []
    for path in sorted(p for p in Path(directory).rglob("*") if p.suffix.lower()==".csv" and p.is_file()):
        try:
            if _is_event_csv(path):
                runs.extend(inspect_csv(path))
        except (OSError, ValueError, csv.Error) as ex:
            errors.append(f"{path}: {ex}")
    return sorted(runs, key=lambda r:(r.utc, str(r.path), r.run), reverse=True), errors
