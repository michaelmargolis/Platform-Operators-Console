# Offline simulator regression

Tester 19.0.0; 15/17 cases passed; 17.56 s wall time.

This is simulated commissioning evidence, not validation of live platform behaviour.

| Case | Result | Points / targets | Simulated seconds | Status |
|---|---|---:|---:|---|
| range | PASS | — | 69.1 | Range check complete — pressure ceiling; near-end plateau (contact lost or equilibrium). Confirm parked position. |
| four-point | PASS | 4/4 | 385.7 | Zero pressure commanded — verify the parked position |
| calibrated-sweep | PASS | 43/43 | 1256.7 | Distance sweep complete; 0 outside tolerance. Confirm parked position. |
| pressure-sweep | PASS | — | 642.5 | Sweep complete — zero pressure commanded; verify parked position |
| manual | PASS | — | 21.3 | Zero pressure commanded — verify the parked position |
| low-sweep | PASS | 9/9 | 230.7 | Distance sweep complete; 0 outside tolerance. Confirm parked position. |
| full-sweep | PASS | 43/43 | 870.9 | Distance sweep complete; 0 outside tolerance. Confirm parked position. |
| slow | PASS | 9/9 | 313.7 | Distance sweep complete; 0 outside tolerance. Confirm parked position. |
| hysteresis | FAIL | 9/9 | 258.6 | Distance sweep complete; 0 outside tolerance. Confirm parked position. 1 point(s) acceptable but not within preferred tolerance. |
| coupled | FAIL | 9/9 | 346.4 | Distance sweep complete; 0 outside tolerance. Confirm parked position. 2 point(s) acceptable but not within preferred tolerance. |
| noise | PASS | 9/9 | 231.7 | Distance sweep complete; 0 outside tolerance. Confirm parked position. |
| holdout-offset | PASS | 9/9 | 236.1 | Distance sweep complete; 0 outside tolerance. Confirm parked position. |
| contact | PASS | — | 60.1 | Range check complete — early plateau; endpoint not verified. Confirm parked position. |
| encoder-drop | PASS | — | 10.3 | Sensor data stale/missing — pressure increases suspended |
| imu-drop | PASS | — | 10.3 | Sensor data stale/missing — pressure increases suspended |
| inverted | PASS | — | 9.4 | Negative lift: check encoder direction and parked datum |
| abort | PASS | — | 12.0 | Held by operator |

## Comparison
Same model: True; same settings: True

| Case | Previous s | Current s | Change s | Result |
|---|---:|---:|---:|---|
| range | 76.3 | 69.1 | -7.2 | PASS → PASS |
| four-point | 407.4 | 385.7 | -21.7 | PASS → PASS |
| calibrated-sweep | 1209.2 | 1256.7 | +47.5 | PASS → PASS |
| pressure-sweep | 642.5 | 642.5 | +0.0 | PASS → PASS |
| manual | 21.3 | 21.3 | +0.0 | PASS → PASS |
| low-sweep | 230.7 | 230.7 | +0.0 | PASS → PASS |
| full-sweep | 870.9 | 870.9 | +0.0 | PASS → PASS |
| slow | 313.7 | 313.7 | +0.0 | PASS → PASS |
| hysteresis | 258.6 | 258.6 | +0.0 | FAIL → FAIL |
| coupled | 346.4 | 346.4 | +0.0 | FAIL → FAIL |
| noise | 231.7 | 231.7 | +0.0 | PASS → PASS |
| holdout-offset | 236.1 | 236.1 | +0.0 | PASS → PASS |
| contact | 72.5 | 60.1 | -12.4 | PASS → PASS |
| encoder-drop | 10.3 | 10.3 | +0.0 | PASS → PASS |
| imu-drop | 10.3 | 10.3 | +0.0 | PASS → PASS |
| inverted | 9.4 | 9.4 | +0.0 | PASS → PASS |
| abort | 17.1 | 12.0 | -5.1 | PASS → PASS |
