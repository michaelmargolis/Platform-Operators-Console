# V23 offline engineering validation

## Data and fitting

Four separate physical captures: 16 Dec 12:25 (0 kg, 35,180 raw rows),
17 Dec 10:53 (0 kg, 35,372), 17 Dec 11:47 (83 kg, 21,406), and 16 Dec
13:20 (0 kg, 20,460; independent holdout). Raw streams are not duplicated.
The full stream contains commanded rather than measured valve pressures.
Deduplicate encoder timestamps, resample to 5 Hz, reject stale/nonfinite
samples, reset history for each capture. Fit nonnegative common lift slopes,
pressure history/deadband, response/creep, and tilt. Independently identified
local roll/pitch derivatives from settled two-axis probes constrain the tilt
fit, avoiding near-singular local response when long holds dominate the
absolute pose fit. The two 0 kg captures contribute 18 probe transitions;
the 83 kg run contributes eight. Each payload has its own fitted parameters.
The unloaded encoder plateau establishes shared sensor travel, not a
physical stop. Censored upper observations provide lower-bound evidence;
a small positive upper continuation slope is a synthetic assumption.
The 83 kg corrected manual top-height typo does not enter the fit or fixture
pressures; original steps provide the observed pressure/encoder/IMU inputs.

Independent 0 kg holdout and training replay RMSE (mm / degrees / degrees):

| Capture | 5-Hz samples | v22 lift / roll / pitch | v23 lift / roll / pitch |
|---|---:|---|---|
| 16 Dec four-point, fit | 4965 | 1.541 / .046 / .088 | 2.586 / .111 / .332 |
| 17 Dec four-point, new fit | 5587 | 7.472 / .244 / .502 | 2.778 / .116 / .248 |
| 16 Dec sweep, independent holdout | 2935 | 2.620 / .051 / .491 | .985 / .047 / .103 |
| 17 Dec 83 kg, fit | 3367 | 30.879 / .265 / .560 | 2.074 / .105 / .046 |

The original training capture fit is worse: a shared model trades away its
single-run accuracy for repeatability and observed local trim response.
Loaded data is training evidence only, not independently validated. The
holdout is a low-range sweep, not validation of the whole travel. Even
0.10° pitch can correspond to about 2 mm rear/front relative lift, so the
simulation is not precision calibration. No assumption about the absolute
platform tare mass is used; 0 kg is no added payload, 83 kg is added payload.
No old D-to-P comparison/recalibration was made.

## Levelling findings

Settled event records do not support repeated trim **after** an already
settled sub-1-mm spread: e.g. 16 Dec point 3 (0.85 mm), 17 Dec 0 kg
point 2 (0.90 mm) and 83 kg point 1 (0.72 mm) all emitted level_result
immediately at the same timestamp. Intermediate live samples sometimes
crossed the threshold before the fixed dwell elapsed. Do not declare a
transient sample a completed point. The 16 Dec sweep at 15 mm attained
0.95 mm spread but was still 1.2 mm below target, so the extra height step
was appropriate (final -0.9 mm). Keep separate height and spread criteria.

Approach refinement was a significant overhead: 20 settled approach
events before the first three anchors of the 16 Dec four-point run, 11
on 17 Dec at 0 kg, and 9 at 83 kg. Actual anchor heights, not nominal targets,
are used for pressure lookup; allow a 3 mm approach band (adjustable 1–5)
instead of 1 mm. Stop height refinement within the previous 5 mm approach
envelope if already within preferred spread. Preserve the independent
highest-point range/backoff rules.

Also note slow manual measurement drift: 17 Dec unloaded point 2 moved
from 87.0 mm / 0.90 mm level spread to 91.0 mm / 2.63 mm by manual
recording. The highest point moved from 195.5 to 198.8 mm while waiting
for manual readings. Retain stability and recheck requirements; don't
automatically move while manual readings are being taken. This drift
cannot be resolved by tighter numerical tolerances and is not fully
represented by the nominal simulated response.

## Validation results

85 automated unit and GUI tests (including simulated-source blocking,
offline no-network tests, 1 mm stop, no unnecessary second probe, and
anchor approach acceptance). All passed with system Python/PyQt5.

Same v22 model and same default inputs (except the new v23 approach and
spread logic): v22 calibrated-sweep completed 43/43 preferred in 1256.65 s;
v23 completed 43/43 preferred in 1243.60 s, 13.05 s shorter.
Fourth-anchor recording milestone 361.65 → 350.35 s (11.30 s shorter).
This isolates controller changes. Fitted-model timing is not comparable
to previous model timings as the simulated plant itself has changed.

With the new model:
- **0 kg**: range and four-point successful; four recorded/qualified
  anchors, 231.2 s including return to parked. The capture-seeded full
  sweep recorded all 43 targets, but had two outside-tolerance and four
  acceptable points; strict overall FAIL. The freshly calibrated sweep
  stopped at 180 mm with 5.23 mm height error/8.71 mm spread (adjustment
  limit). 9 of 17 scenarios satisfied strict runner criteria. This model
  reveals unresolved unloaded sweep sensitivity/hysteresis/trim limits.
- **83 kg**: 16/16 scenarios met their strict criteria (unloaded-only
  holdout offset excluded). Four-point 4/4 qualified in 252.15 s;
  capture-seeded full sweep 37/37 preferred (0.945 mm worst height
  error, 1.954 mm worst spread), 529.4 s including parking. Freshly
  calibrated sweep 35/35 preferred. This is model-based rehearsal,
  not physical validation.
- Fault injection/hold tests passed at both payloads. No live platform
  connection, no changes to pressure limits, output or runtime POC.

The JSON results for both payloads and old-model comparisons are provided
in simulator_baseline/. Original baseline files are retained. Inspection
of strict failures is intentional; do not change acceptance limits merely
to make simulation pass. Review automatic live commissioning before use.

## Reproduce fit (optional, offline)

Requires NumPy and SciPy for this command only. From an existing POC root
with the four capture folders under captures/:

```bat
python -m tools.platform_measurement_tester.fit_simulator captures/20261216_122512_b4fb4c/full.csv captures/20261216_132041_ee5481/full.csv captures/20261216_122512_b4fb4c/pressure_steps.csv --extra-zero captures/20261217_105251_adec8a/full.csv --extra-zero-steps captures/20261217_105251_adec8a/pressure_steps.csv --loaded captures/20261217_114710_32186c/full.csv --loaded-steps captures/20261217_114710_32186c/pressure_steps.csv --output simulator_model_refit.json
```

Keep the holdout independent. The fitter stores source SHA256 hashes.
Use `--model simulator_model_refit.json` on simulator_runner to test a
candidate before replacing the bundled model. Do not use simulated data
to generate live D-to-P calibration.
