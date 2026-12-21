# V24 direct D-to-P validation — release verification

## Results

- Full default 10–30 mm sequence contains 11 settled targets, including
  15.5 mm in both directions, with the turning point once.
- Verified the exact experimental CSV SHA-256:
  `b4ddcd86998ad09dad6d7988d783b973d3d6bf573b910548d5ff89df04f9005d`.
- Numerical parity against the v258 POC geometry and D-to-P lookup for
  every point at payloads 0, 50, 83, 100 and 150 kg, both branches.
  At 83 kg / 15.5 mm ascent the calculated words in channel order are
  1893 / 1930 / 1893 / 1930 / 1893 / 1854 mbar.
- Invalid headers, row shapes, nonfinite/out-of-range pressure, backwards
  travel, pressure-ceiling saturation and contact-limit violations rejected.
- Core fault tests: stale/missing data, negative lift, excess inclination,
  the actual-lift stop and failure to settle hold the last output vector.
- Mocked physical-mode Qt workflow: no four-point data, exact vectors,
  all 11 rows despite deliberately injected 7 mm misses, no Festo readback,
  provenance and contraction fields, automatic return, partial/copy save
  controls, disarm and results review. No physical hardware was contacted.
- Offline Qt workflows for both basic and fitted realistic twins use
  simulated sensors only, no network sockets, complete and reopen results.
- The existing 85 regression checks passed without changes to the old
  test behaviour. Added seven D-to-P checks including UI, file and
  controller coverage.

## Realistic simulator (accelerated virtual test clock, no network)

| Payload | Range | Actual-lift stop | Settled points | Virtual duration | State |
|---|---|---:|---:|---:|---|
| 0 kg | 10–30 mm | 45 mm | 11/11 | 74.3 s | Done / parked |
| 83 kg | 10–30 mm | 45 mm | 11/11 | 80.8 s | Done / parked |
| 0 kg | 10–140 mm | 160 mm | 33/33 | 196.8 s | Done / parked |
| 83 kg | 10–140 mm | 160 mm | 33/33 | 339.0 s | Done / parked |

All four runs had at least one height/level tolerance failure at every
settled target using the nominal fitted simulator and default ±1 mm /
2 mm spread. This is deliberately reported, not concealed by levelling or
treated as a software failure. For example at 83 kg, 15.5 mm ascent
the simulated mean error was approximately −0.10 mm and spread 3.53 mm.
This is not independent physical validation; the fitted model is derived
from related data. No contact loss was simulated during these four runs.
No changes to the plant or to existing test limits were made to pass
these workflow checks.

The simulated values in this report are NOT pressure-calibration results.
Physical test still requires independent rig checks, approved range and
secured inert ballast. The direct sweep does not emulate POC's dynamic
per-muscle hysteresis blending; this is intentional so the branches are
evaluated separately.

## Release contents

All files below are relative to `tools/platform_measurement_tester/`.
The ZIP is a complete tester package; unchanged files are retained.

Modified:
- `__init__.py` — version 24.0.0
- `app.py` — stream validation result metadata
- `pressure.py` — independent direct-sweep state machine
- `pressure_ui.py` — new page, status and recorded metadata
- `requirements.txt` — NumPy for POC lookup/kinematics
- `README.md` — workflow and scope
- `tests/test_twin.py` — assert four sub-tabs

Added:
- `dtop_validation.py` — immutable file verification and direct-branch planning
- `dtop_ui.py` — file chooser, range/preview/start, review table/plots
- `dtop_reference/__init__.py` — offline reference package marker
- `dtop_reference/cfg_SuspendedPlatformMdx.py` — unchanged reference v258 source
- `dtop_reference/kinematics_V3.py` — unchanged reference v258 source
- `dtop_reference/d_to_p.py` — unchanged reference v258 source
- `examples/wheelchair_DtoP_experimental_20261218.csv` — user-selected experimental example, never automatically activated
- `tests/test_dtop_validation.py` — new test coverage
- `V24_VALIDATION.md` — this release report

No production POC files modified or added outside the tester directory.
