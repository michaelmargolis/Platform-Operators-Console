# angular_cues.py ver 2
"""Compatibility re-export of POC NL2 angular mapping (one shared implementation)."""
from sims.nolimits2.angular_cues import (
    EULER, SINE, GRAVITY, SINE_GUARDED, MODES, MODE_LABELS,
    VERTICAL_BLEND_START_DEG, VERTICAL_BLEND_FULL_DEG, guarded_sine_roll,
    normalize_quaternion, gravity_up_local, map_angular_cue, remap_capture_rows,
)
