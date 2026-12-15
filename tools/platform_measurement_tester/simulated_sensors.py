"""Deterministic synthetic instrument readings for workflow tests only.

No platform or CAD model, nor feedback from the external visual twin.
The source is the last six pressure words sent by PressureTab.
"""

from .pressure import FL, ROLL, PITCH
from .protocols import EncoderFrame
from .measurement import axis_mapping, gravity_up

SIMULATED_TRAVEL_MM = 205.0


def simulated_pose(words):
    """Model a parked deadband, monotonic rise, contact-loss plateau and tilt.

    Arbitrary coefficients deliberately give the levelling routine a coupled,
    nonzero roll/pitch error to correct; they are not calibration data.
    """
    p = words[FL]
    differences = [v - p for v in words]
    height = max(0.0, min(SIMULATED_TRAVEL_MM,
                          (p - 1200) * .06 + sum(differences) * .0005))
    if height < .5:
        return height, 0.0, 0.0
    roll = .4 + sum(d * w for d, w in zip(differences, ROLL)) * .002
    pitch = .65 + sum(d * w for d, w in zip(differences, PITCH)) * .004
    return height, roll, pitch


def frames(words, now, channel=0):
    h, roll, pitch = simulated_pose(words)
    readings = [0.0] * 6
    readings[channel] = -h  # upside-down installation
    angle = (roll, pitch, 0.0)
    return (EncoderFrame(tuple(readings), int(now * 1000) % 2**32),
            angle, gravity_up(angle, axis_mapping("X,Y,Z")), (0., 0., 0.))
