<!-- GROUND_LOADING_VERTICAL_ROLL_BLEND.md ver 1 -->
# Ground-Loading near-vertical roll correction

This update adds the **Sinusoidal Roll (vertical blend)** cue and two regenerated
dynamic candidates: **Flying Beast [Dynamic 6x Vertical Blend]** and
**Wilderness Park [Dynamic 6x Vertical Blend]**. Both retain their existing 6x
roll ceiling and yaw-reduction curves.

Use a complete existing checkout with all updates through **v258**, including
the v258 6x dynamic-profile extension. These are delta/data packages, not
standalone installations. POC and MDX Ride Analyzer both become **v259**.
Release notes are consolidated in the root `changelog.txt`.

## Install the files

Close POC and Analyzer. Keep a copy of the current working checkout and ride
catalogue so you can restore the preceding version if needed.

| Delivered file | Required action |
| --- | --- |
| `POC_v259_Ground_Loading_Vertical_Roll_Blend_delta.zip` | Extract into the existing repository root on the POC computer **and** the Analyzer computer. This is the folder containing `poc.py` and `file_versions.txt`. Preserve all archive paths and replace its listed existing files. |
| `Analyzer_v259_Flying_Beast_Wilderness_Vertical_Roll_Blend.zip` | Extract into the updated repository root on the Analyzer computer. It adds the new study recordings, the two preceding study profiles for A/B comparison, and the original capture companions. |
| `Ground_Loading_Vertical_Roll_Blend_Report.html` | Open in a browser for the results, plots and qualification scope. A copy is also under `docs/ground_loading_vertical_blend_results/`. |
| `Ground_Loading_Vertical_Roll_Blend_Research_v259.zip` | Optional: extract into a separate research directory for reproducibility and detailed arrays. Do not install this archive over a live catalogue. |

The source delta replaces exactly these existing files:

| Repository-relative path | Action and purpose |
| --- | --- |
| `sims/nolimits2/angular_cues.py` | Replace: shared roll correction used by production and Analyzer. |
| `sims/nolimits2/ride_config.py` | Replace: accepts the new opt-in cue in candidate definitions. |
| `tools/sim_player/angular_cues.py` | Replace: re-exports the shared cue for Analyzer. |
| `tools/nl2_dynamic_profiles/__main__.py` | Replace: allows explicit `--cue sine_guarded` in offline generation. |
| `tools/sim_player/tests/test_v7_gui.py` | Replace: GUI regression expectations include the appended cue. |
| `runtime_dependencies.txt` | Replace: declares the runtime changes in both applications. |
| `file_versions.txt` | Replace: global release and per-file version inventory. |
| `changelog.txt` | Replace: consolidated release history. |

The source delta adds `tests/test_nl2_sine_guarded_v259.py`, this guide, the
results folder, two intact official ZIPs under `exports/dynamic_candidates/`,
and a path-by-path SHA-256 inventory. It contains no local POC configuration,
telemetry INI, live ride catalogue, or installed preferred-variant bundle.

Run from the repository root:

```text
python version_check.py
```

On Windows, `py version_check.py` is equivalent. Both runtime versions should
show **v259**. No new runtime dependency is required.

## View and compare in Analyzer / Visualizer

1. Start the updated Analyzer. Use **Open > Review dynamic motion profiles...**
   and **Results folder...** to select `studies/nl2/dynamic_profiles/`. This parent
   folder contains both the new `ground_loading_vertical_blend_v259` profiles
   and the preceding `ground_loading_remaining_roll_yaw_6x_v258` profiles.
2. Select **Ground-Loading Platform** and Flying Beast or Wilderness Park.
   Choose the new **Dynamic 6x Vertical Blend** profile as A and the preceding
   **Dynamic 6x Roll-Yaw** profile as B. Select a common repeat recording.
   Leave **Recalculate from original timing session** unchecked for this A/B
   comparison, then choose **Open for review**.
3. Inspect roll and muscle travel around **60.9 s** and **72.9 s** for Flying
   Beast, and **113.75 s** for Wilderness. Also review Flying Beast near
   **87.4 s**, where the largest remaining calculated step occurs in repeat01.
   Times are approximate ride elapsed/reference times and differ slightly by
   recording; use the supplied event plots as a guide.
4. Start the existing Visualizer using the Ground-Loading model and Twin v2.
   In Analyzer choose **Twin > Visualizer settings**, enable output to that
   receiver, and press Play. On the same computer the usual receiver is
   `127.0.0.1:10020`; use your configured receiver address if different. Analyzer
   sends the calculated pose and muscle lengths with zero pressure commands.
5. For a fresh raw replay of **the new profile alone**, enable **Recalculate
   from original timing session** and choose
   `captures/dynamic_source/session_20261114T103937_c5ee9423/`. The new profiles
   carry hashes of the exact v259 processing files. Old v258 profiles still
   work through their saved diagnostic recordings; raw replay correctly flags
   their earlier source hashes rather than silently accepting a changed build.

The delivery includes motion recordings and original telemetry, not a new
ride-reference video or a Visualizer executable. Existing registered videos
can be used normally. The tests exercise saved/raw Analyzer recordings and
every-frame Twin packet serialization; a Qt window and physical Visualizer
installation were not available in the analysis environment.

## Import in POC

1. Select **Ground-Loading Platform**, deactivate and fully park.
2. Open the **Profile** tab and **Import dynamic candidates...**. Navigate to
   `exports/dynamic_candidates/` and import the two ZIPs whose labels are:

   - `Flying Beast [Dynamic 6x Vertical Blend]`
   - `Wilderness Park [Dynamic 6x Vertical Blend]`

3. Leave each inner ZIP intact. POC verifies its deployment/profile/qualification
   bindings and appends a new candidate. Import does not change an existing
   preferred variant. Follow any normal refresh/restart message from POC.
4. Use the established candidate review and commissioning process. To reproduce
   the study, retain the default ground-loading geometry and 15 mm operating
   clearance, the existing 0.5 mm workspace guard, 100% analysis intensity and
   the profile's frozen telemetry settings. Both rides retain a -20 mm ride
   neutral offset. Flying Beast retains legacy-height heave; Wilderness retains
   normalized-height heave with amplitude 0.9.

If a park already has a preferred variant, POC hides its other candidates.
The import preserves that preference. Analyzer review remains available.
There is no temporary candidate override in the current POC UI. If you choose
to retire the existing preferred variant for commissioning, load it, fully
deactivate/park, enable **Debug > Review mode**, and use **Review > Reject this
variant**. That changes the catalogue persistently and has no UI undo; keep
your catalogue backup. Do not mark a candidate preferred merely to expose it.

## What the correction does

The legacy sine cue calculates bank from the lateral and vertical components
of the local gravity vector. Near vertical pitch both components approach
zero, making the bank angle ill-conditioned. Tiny quaternion changes can then
produce a large roll command, even with a smooth dynamic gain curve.

The new cue uses the same normalized quaternion and sign convention. For
absolute pitch through **70 degrees**, the roll calculation is exactly the
legacy sine calculation. From **70 to 85 degrees**, cubic smoothstep blends
that result toward the lateral gravity component. At **85 degrees and above**,
it uses gravity roll directly, so there is no division by a vanishing magnitude
or unstable bank-angle evaluation. The value and first derivative are continuous
at both boundaries.

Only roll is replaced. Surge, sway, heave, pitch and yaw preserve their previous
processed values. All gain knots, knot times, static-fallback multipliers,
reference bytes, geometry and physical-axis bounds are unchanged. A fallback
therefore retains the same multipliers but receives the corrected roll input.
The existing Euler/sine/gravity modes and default ride choices retain their
previous behavior; the new cue is activated by the two new candidate profiles.

The blend is a correction to attitude mapping, **not an actuator rate limiter**.
It cannot eliminate steps caused by real rapid motion or widely spaced fresh
telemetry samples. The largest remaining Flying Beast step is documented in
the results. The configured roll bound remains +/-8 degrees; 6x is a gain
ceiling, not a sixfold increase in that physical bound.

## Validation scope

The report gives before/after values for all three recordings of each ride,
native production parity, saved/raw Analyzer parity, static fallback,
phase-offset tests, forced-loss tests, finite blend envelopes, and official
export/import checks. Other rides are replayed with their existing cues to
verify that adding this opt-in mode does not change their commands.

All three existing recordings informed the final blend choice. Repeat03 retains
its historical held-out role for the original gain fit, but is not an unseen
test of this new cue. Calculated command steps at 50 ms intervals are not
measurements of actuator speed, acceleration or jerk. A continuous attitude
mapping and finite sampled timing checks do not establish bounds under arbitrary
packet gaps, arbitrary clock jitter, or on the physical platform.

The profiles remain offline-qualified, uncommissioned candidates. No hardware
commands, live catalogue installation, preference change or physical approval
was performed while preparing this delivery.
