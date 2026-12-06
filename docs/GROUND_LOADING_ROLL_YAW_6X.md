<!-- GROUND_LOADING_ROLL_YAW_6X.md ver 1 -->
# Ground-Loading smooth roll/yaw candidates — v258

This delivery contains smooth dynamic candidates for **Mdx Logo Coaster** and
**Blackbird**, with a roll multiplier ceiling of 6 and selective yaw reduction.
Use an existing complete POC checkout with all updates through v257 applied.
Apply the accompanying v258 delta on both the POC computer and the computer
running MDX Ride Analyzer before opening or importing these profiles.

## Files and installation

Close POC and Analyzer. Extract
`POC_v258_Ground_Loading_Roll_Yaw_6x_delta.zip` **into the existing repository
root**, the folder containing `poc.py` and `file_versions.txt`. Keep the archive's
directory structure and allow replacement of the listed modified source files.
It is a delta, not a standalone installation. Preserve a copy of the working
checkout and local ride catalogue if you need to restore the previous setup.

Run the repository version check from that root:

```text
python version_check.py
```

On Windows, `py version_check.py` is equivalent. Both runtime versions should
show v258. No dependency update is required for the profile extension.

| Location inside the repository | Purpose | What to do |
| --- | --- | --- |
| `exports/dynamic_candidates/` | Two official candidate ZIPs, one per ride | Leave these ZIPs intact and import them through POC |
| `studies/nl2/dynamic_profiles/ground_loading_roll_yaw_6x_v258/` | Profile JSON, reference trajectory, validation and three diagnostic recordings per ride | Open this directory in Analyzer |
| `captures/dynamic_source/session_20261114T103937_c5ee9423/` | Original MDX and Blackbird recording companions | Optional raw replay input; saved-profile review does not require it |
| `docs/GROUND_LOADING_ROLL_YAW_6X.md` | This operating guide | Read before importing |
| `docs/ground_loading_roll_yaw_6x_results/` | Measured performance and independent verification results | Inspect the results and limits of the checks |
| `PACKAGE_CONTENTS_SHA256.txt` | Package file inventory and hashes | Use to verify the extracted delivery |

The outer ZIP installs source changes and adds export/review files. It does not
replace `poc_config_local.json`, telemetry INIs, the user's ride catalogue or
existing runtime profile bundles. Importing a candidate is a separate POC action.

## View in Analyzer and Visualizer

1. Start the updated Analyzer. Open **Open > Review dynamic motion profiles...**
   and set **Results folder...** to
   `studies/nl2/dynamic_profiles/ground_loading_roll_yaw_6x_v258/`.
   Alternatively run this command from the repository root on Windows:

   ```text
   py -m tools.sim_player studies/nl2/dynamic_profiles/ground_loading_roll_yaw_6x_v258
   ```

2. Select **Ground-Loading Platform**, choose the park, and select its 6x
   roll/yaw profile as **A**. Choose a common recording; `repeat03` is the
   recording reserved for validation. Leave **Recalculate from original timing
   session** unchecked to use the supplied saved diagnostics. Choose
   **No B - review A only** or the available fallback comparison, then
   **Open for review**.
3. Use the **Gains / video** view and motion plots to inspect the gain curves,
   roll, yaw and muscle travel. Extended roll gains are plotted from 0 to 600%;
   other gain plots retain their 0 to 200% scale.
4. Start the existing Visualizer with the Ground-Loading model and Twin v2
   support. In Analyzer choose **Twin > Visualizer settings** and enable output
   to that receiver. On the same computer, use `127.0.0.1`, UDP port `10020`,
   unless your receiver uses another configured port. For another computer,
   use its configured receiver IP. Press Play in Analyzer; the Visualizer
   receives the calculated pose and muscle lengths at up to 20 Hz. Analyzer
   sends zero command pressures.
5. To check raw causal replay, enable **Recalculate from original timing
   session**, select the supplied session folder under `captures/dynamic_source/`,
   and reopen the same recording. This requires the matching v258 processing
   source files; the supplied saved diagnostics are the portable review route.

The package contains motion review data, not a new ride-reference video or a
Visualizer executable. Existing registered ride video can be used normally.

## Import and select in POC

1. Use the updated POC with **Ground-Loading Platform** selected. Deactivate
   and fully park before importing.
2. Open the **Profile** tab and choose **Import dynamic candidates...**. The
   default directory is `exports/dynamic_candidates/`. Use **Import selected**
   for each package, or **Import all** when the displayed list contains exactly
   the intended two. Identify them by these exact candidate labels:

   - `Mdx Logo Coaster [Dynamic 6x Roll-Yaw]`
   - `Blackbird [Dynamic 6x Roll-Yaw]`

3. Confirm the normal POC import. Each package is integrity-checked and appended
   as a new **candidate**. A successful append-only refresh normally makes it
   available without a restart. If POC reports that it could not refresh the
   live catalogue, reload NoLimits2 or restart POC as the message directs.
4. Select the desired candidate and use the established commissioning process.
   The imported settings carry the frozen cue, gains, ride neutral and fallback
   used by the analysis. Use the recorded base/global settings and the default
   15 mm operating clearance to reproduce the study. Import does not change
   telemetry INIs or a saved clearance override. Several setting differences
   produce warnings rather than automatic rejection; changing them invalidates
   the comparison even if POC remains runnable. Platform/geometry/convention
   incompatibility is rejected; a runtime viewed-train/car/seat mismatch latches
   the existing dynamic fallback.

### If a ride already has a preferred variant

POC intentionally hides new candidates while a preferred variant exists for
that park. The import does not alter this preference. Analyzer can still review
the new candidate immediately.

There is no temporary candidate override in the current POC UI. If you intend
to retire the existing preferred variant during commissioning, load it, fully
deactivate/park, enable **Debug > Review mode**, and use **Review > Reject this
variant**. This persists a rejected status and then exposes available
candidates for that park. The UI has no undo for that review decision; retain
your catalogue backup if restoration may be needed. Do not select the new
candidate as preferred merely to make it visible: that review action rejects
the other variants of the same park.

## What the profiles change

The frozen telemetry settings match the repository's default NoLimits telemetry
INI. The ride-specific processing retained from the previous dynamic analysis is:

| Setting | Mdx Logo Coaster | Blackbird |
| --- | --- | --- |
| Angular cue | Euler | Sine |
| Ride-neutral height offset | -20 mm | -20 mm |
| Heave mode | Normalized height | Normalized height |
| Normalized-height amplitude | 0.8 | 0.9 |
| Base variant gain scales | 100% on all six axes | 100% on all six axes |
| Analysis intensity | 100% | 100% |

- Roll and yaw gains are fitted jointly over the ride reference timeline. Roll
  is bounded by 6x; yaw can be reduced from its previous dynamic curve to give
  roll more room. The objective rewards actual roll amplitude and then retains
  yaw where that roll performance allows.
- Surge, sway, heave and pitch retain their previous dynamic gain curves. Each
  ride retains its existing cue, ride-neutral setting and separately qualified
  static fallback.
- Gain curves use the existing C1 smoothstep interpolation and a maximum
  derivative of 1 multiplier unit per second of reference progress. A 6x
  ceiling is not a constant 6x gain and is not a sixfold physical roll angle.
  The configured roll-axis limit remains ±8 degrees; actuator travel and
  underside clearance can impose smaller limits when other axes are active.
- The default 15 mm operating clearance, its existing 0.5 mm workspace guard,
  muscle limits and workspace/final output limiting are unchanged. The fitting
  uses additional geometric reserve and checks timing/transition scenarios;
  see the accompanying results for the measured margins on each recording.
- The v258 extension is explicitly limited to `platform_v2`. Other dynamic
  axes and every static fallback multiplier remain within 0..2. Ordinary
  profile generation still uses its existing 2x ceiling.

Smooth gain curves do not establish a physical actuator speed, acceleration or
jerk limit. The delivered evidence measures the generated command steps and
tests the software geometry, synchronisation and fallback paths. Physical
response and comfort remain part of commissioning on the platform.

The final report also compares separately fitted smooth 4x profiles. Raising
the ceiling from 4x to 6x adds 1.58% mean absolute roll for MDX and 4.46% for
Blackbird on the held-out recording. Most of the gain over the previous 2x
dynamic profiles is already available at 4x under these smoothness and
transition constraints. The requested 6x candidates are the two importable
rides in this delivery; the 4x cases are retained as research comparisons.

## Modified and added files

**Modified existing files:**

- `tools/nl2_sync/profile.py` — explicit roll-only gain policy and schema/2.
- `tools/sim_player/dynamic_review.py` — diagnostic validation using declared
  per-axis limits.
- `tools/sim_player/dynamic_panel.py` — 600% roll plotting for extended profiles.
- `tools/sim_player/tests/test_dynamic_profile_review.py` — extended-profile
  review regression.
- `runtime_dependencies.txt` and `file_versions.txt` — both runtimes v258 and
  tracked file versions.
- `changelog.txt` — consolidated release notes.
- `docs/POC_DYNAMIC_PREPARATION_V202.md` — current import wording and extension
  reference.

**Added files:**

- `tests/test_dynamic_roll_extension_v258.py` — compatibility and guard tests.
- This guide and the results under `docs/ground_loading_roll_yaw_6x_results/`.
- Two candidate ZIPs under `exports/dynamic_candidates/`.
- The new `ground_loading_roll_yaw_6x_v258` study folders and their diagnostic
  recordings.
- The MDX/Blackbird subset of the source session under `captures/dynamic_source/`.
- `PACKAGE_CONTENTS_SHA256.txt`, the exact delivery inventory.

The supplied profiles are offline-qualified candidates, not automatically
preferred or physically commissioned rides. All packaging and verification
uses isolated catalogues and null/fake output interfaces.
