# Platform Measurement Tester v28.0.0

## V28 — Arduino Nano and XIAO scale support

Extract the complete ZIP to the existing POC repository root (with previous
updates applied). No new PC dependencies. Both scale types use 115200 baud
and the same V2 data fields. The connection waits for possible Nano reset,
probes STATUS, and starts the MicroPython server via REPL only if needed.
The Nano always runs its server; no REPL or firmware change on XIAO is
needed. Successful handshakes identify nano, samd or rp2. No automatic tare.
Close the Arduino Serial Monitor, Thonny or scale logger before connecting.
The Weight tab procedure, measurement limits, stability gating and raw CSV
precision remain unchanged. The v27 noise display still rounds to 10 g.

Run the offline simulator with either real USB scale:
```powershell
py -3.11 -m tools.platform_measurement_tester --twin --realistic --usb-scale
```

Changed: `__init__.py`, `app.py`, `weight.py`, `scale_link.py`,
`README.md`, `tests/test_weight.py`, `tests/test_dtop_validation.py`.
No files added or removed. See validation in the release notes supplied
with the Nano firmware. Physical USB connection and weighing must be tested
on both boards before relying on measurements.

## V27 — scale readout and window sizing

Extract this ZIP into the existing POC repository root, preserving
`tools/platform_measurement_tester/`. Same dependencies and launch
commands as V26. No XIAO firmware or calibration changes are required.

* The main tab panel scrolls when its natural minimum size exceeds the
  available window. The top-level window can remain within a smaller
  display, including on high-DPI systems. Global Hold and Return to
  parked position controls remain outside the scrolling panel.
* The optional scale status line reserves its height when disconnected,
  so connecting the scale does not increase the required tab height.
* Weight tab noise is displayed to 0.01 kg (10 g); for example,
  0.003737 kg displays as 0.00 kg and 0.026 kg as 0.03 kg.
  The underlying measurements, raw CSV values and stability decisions
  retain their original precision. Missing noise displays as a dash.
  Detailed scale diagnostics are available as tooltips.
* `OK,READY,2,samd` indicates a successful USB protocol handshake.
  A Windows Qt setGeometry warning is a window sizing issue, not itself
  a scale communication failure.

Offline physical-scale rehearsal remains:
```powershell
py -3.11 -m tools.platform_measurement_tester --twin --realistic --usb-scale
```

Modified relative to V26: `app.py`, `weight.py`, `__init__.py`,
`README.md`, `tests/test_weight.py`, `tests/test_dtop_validation.py`.
No files added or removed. Added regression coverage at 800 × 600 for
scale connection, noise formatting, preserved CSV precision, long errors
and disconnection. Windows/high-DPI hardware verification remains pending.

## V26 — real USB scale with offline simulator

Extract the complete V26 ZIP into the POC repository root, preserving
`tools/platform_measurement_tester/`. Use the existing V25 environment.
No firmware reflash or new Python packages are required if the V25
requirements (including pyserial) are installed.

### XIAO boot configuration

Keep the three calibrated V2.1 MicroPython modules in the device root:
`scale_proto_v2.py`, `scale_cal_v2.py` and `scale_usb_v2.py`.
Keep existing `scale_cal_0.txt` and `scale_cal_1.txt` files; these contain
the scale-specific calibration. Do not copy calibration between scales.

Using Thonny, stop any current code with Ctrl+C and save this two-line
program on the MicroPython device as `main.py` (replace any older
main.py that starts live readings):

```python
from scale_proto_v2 import usb
usb()
```

Power-cycle the XIAO. It runs the request/response USB server. A connected
terminal may see `OK,READY,2,samd` or `OK,READY,2,rp2`; early boot
messages can be missed when USB enumerates. No automatic tare occurs.
Do not run the editor buffer using F5 on a memory-constrained SAMD21.
Close Thonny and the standalone logger before starting the tester.
The same V2.1 modules also work without main.py, because the tester
interrupts any existing live loop, imports the installed V2 USB
function in the REPL and starts it. On clean disconnect the tester sends
EXIT; reconnecting starts the server again. A power cycle runs main.py.

### Run with a physical scale

From the repository root:

```powershell
py -3.11 -m tools.platform_measurement_tester --twin --realistic --usb-scale
```

For the simpler synthetic platform model, omit `--realistic`.
`--usb-scale` is only allowed with the offline twin; it is rejected
with `--live`, without `--twin`, or with `--twin-ip`.
No physical encoder, IMU or Festo connection is opened in this mode.
All platform motion, height, attitude and pressure commands are simulated.
The scale remains disconnected until explicitly connected. The banner
and Weight tab identify the real USB scale and simulated platform.
Omit `--usb-scale` for the original simulated scale; normal live and
measurement-only modes continue to support the same optional USB scale.

1. Connect the XIAO over USB. In Weight, select **Refresh ports**, choose
   the XIAO COM port and click **Connect scale**. The dedicated serial
   reader uses the same protocol as live mode. If a handshake fails,
   check the port and firmware, disconnect and reconnect.
2. Observe the unloaded reading, then apply an independently known test
   mass safely on the external bench scale. Wait for STABLE.
3. Click **Capture payload**, remove the load and click **Use for test**.
   Confirm the captured payload stays in Pressure Control, within 0.1 kg
   rounding, even after the real scale reading falls.
4. Start a normal simulator measurement or pressure test. Check the CSV
   for `measurement_source=simulated`, `scale_source=USB`,
   `payload_source=USB`, calibration generation, weight and age.
   Simulator data remains disallowed as live-platform calibration input.
5. Unplug the scale during the offline run. A missing or stale reading
   must not be offered as a new capture or replaced with synthetic weight.
   The captured payload and simulated run remain available. After a
   disconnect/reconnect, the next capture requires a fresh stable reading.
6. Optionally rehearse manual platform weighing with an available safe
   external test load greater than 20 kg representing the platform.
   Use the V25 offline manual hold workflow below. Select
   **Manual platform weighing (rehearsal)** and confirm *simulated*
   transfer only. The resulting platform_mass snapshot uses physical
   scale readings but simulated platform data; it is not a measurement
   of the unloaded platform. Never put the scale under a real platform
   for this rehearsal.

V26 does not change POC, D-to-P, platform mass persistence, simulator
physics or the V2.1 calibration format. The real scale does not drive
the simulator automatically; captured payload is still explicitly applied.

### Validation and modified files

97 tests passed using offscreen Qt and unittest discovery. New coverage
includes the serial worker handshake with mocked USB responses, source
selection in both simulator modes, disconnect/staleness without synthetic
fallback, payload capture, simulated-platform snapshots and refusal to use
simulator calibration for live operation. Invalid CLI combinations were
checked. Physical COM-port operation and actual XIAO boot remain to be
verified on the hardware.

Modified since V25: `README.md`, `__init__.py`, `app.py`,
`pressure_ui.py`, `weight.py`, `scale_link.py`,
`tests/test_weight.py`, and `tests/test_dtop_validation.py`.
No new or removed files. All other V25 files are unchanged.

## Optional USB scale and manual platform weighing

Extract the full ZIP into the POC repository root, retaining tools/platform_measurement_tester/.
Requires an existing complete checkout with prior updates applied for live POC integration.
Use the existing V24 Python environment and requirements. No firmware change from XIAO V2.1.
The tester starts with the scale disconnected. Skip Weight to keep the usual workflow.

### Rehearse first

Run from the repository root with `py -3.11 -m tools.platform_measurement_tester --twin --realistic`
or use --twin alone. Without --usb-scale, both modes use a synthetic scale. Weight → Connect scale.
The simulated input is a manually adjustable mass, independent of pressure and lift.
It simulates two seconds of settling after changes. It does not model contact, tipping,
support reactions or the effect of the scale on encoder travel.

* Enter 75.5 kg, wait for STABLE, Capture payload, change input to zero and Use for test.
  Verify Payload (kg) stays 75.5. Simulate signal loss to check stale handling.
* To rehearse platform capture, clear signal loss, set Pressure Control payload to 0,
  select Manual platform weighing in Weight, arm the offline twin, and use Pressure →
  Apply manual with all six simulator targets at zero. Wait for Manual pressures held.
  Enter 19 kg then 41.25 kg in Weight. Only the second qualifies after settling.
  Confirm simulated transfer, record and inspect snapshots.csv. This is a software
  exercise at zero lift. Never interpret these inputs as physical actuator settings.

### Physical scale

Close Thonny and the standalone logger. Use Weight → Refresh ports and select the
dedicated XIAO port. Connect sends Ctrl+C and a MicroPython REPL command to that
device. Verify its identity first. The link uses STATUS information from READ replies,
without automatic tare or calibration. Verify the empty reading and a reference
weight before use. On error disconnect and reconnect. Live samples expire after 2 s.
The separate USB worker cannot command valves. A scale fault blocks new weight
captures and does not stop an ongoing pressure test.

For external weighing, leave Manual platform weighing clear. While disarmed capture
a stable payload in 0–100 kg. Use for test explicitly applies the latched value to
0.1 kg. Verify the actual load matches before arming. A manual change clears scale
attribution. Loading a different calibration may change Payload. Review it again.

### Unloaded platform experiment

Use the approved independent support, isolation and exclusion procedure described
in Live pressure control below. A central scale alone may be unstable. Verify the
fixture independently, prevent tipping and never reach beneath a pneumatically
supported platform. Keep the moving area clear. Do not use an occupied platform.
If safe placement, removal and load transfer cannot be established, skip this test.

Set payload 0 before arming. Select Manual platform weighing. Arm starts recovery
logging. Use existing Pressure Control → Pressure manual controls for all movement
including raising for insertion, controlled lowering, raising for removal and final parking.
Weight never initiates motion or changes interlocks. The running scale value appears
in Pressure Control. Compare settled points at different support pressures. Check
that the scale alone carries the full vertical reaction, including any residual muscle
forces, and account for any fixture mass. A stable reading over 20 kg only screens
for contact. Record only after independent confirmation. The button requires an
armed, recording, settled manual hold, stable encoder/IMU and fresh STABLE weight
above 20 kg. Save via Review & Save. Repeat to check reproducibility.

The platform_mass snapshot records a single accepted scale sample with averaged
sensor readings, commands and available readback. Full and pressure-step CSVs include
latest scale fields, receipt UTC, age, sequence and calibration generation. Repeated
sequence numbers identify reused samples. Times represent asynchronous receipt,
not simultaneous acquisition. Recorded platform mass is used in session totals only.
On restart platform mass defaults to 40 kg. Recheck any restored numeric payload.
D-to-P validation, POC configuration and simulator physics retain their V24 assumptions.

### V25 package changes and checks

Modified README.md, __init__.py, app.py, pressure_ui.py and tests/test_dtop_validation.py.
Added scale_link.py, weight.py and tests/test_weight.py. Other V24 files unchanged.
94 tests passed using offscreen Qt and unittest discovery, including synthetic USB
frames and both offline weighing workflows. Physical hardware has not been tested.


## Purpose and scope

Evaluate one linear encoder (existing MultiEncoderTeensy firmware) and
JY901-BT inclinometer; optionally command the six Ground-Loading Platform
valves for static manual, pressure-sweep, four-height levelling, calibrated distance sweeps and direct D-to-P validation.
Measurement-only mode remains the default and works with either/both sensors.
Live mode is an engineering commissioning tool, not the POC motion or
safety controller. The legacy manual, pressure and calibrated-distance tests continue
to bypass POC pose/DtoP control. The new D-to-P validation mode uses POC's
level-pose IK and pressure table lookup only, not the full ride controller,
park/unpark or runtime workspace/hysteresis blending. It is not for occupied
operation.

## v24: direct experimental D-to-P validation — no four-point test needed

Extract **Platform_Measurement_Tester_v24.zip** directly into an existing
complete POC checkout with prior updates applied. This is a full tester-only
package, not a POC runtime update. The newly added NumPy dependency is used
for the D-to-P feature, using the existing POC IK and CSV reader; other modes
retain their original behaviour. Install requirements if needed:

```powershell
py -3.11 -m pip install -r tools/platform_measurement_tester/requirements.txt
py -3.11 -m tools.platform_measurement_tester --twin --realistic
```

For physical engineering testing, use `--live` instead of the twin arguments.
The normal live arm requirements, local Ground-Loading configuration,
inverted FL encoder, verified IMU datum, independent safety procedures and
advisory-only Festo pressure readback remain unchanged. Use only secured inert
ballast and an unoccupied clear rig. The tester is not a safety controller.

### Workflow

1. Set the **Payload (kg)** before arming; tare is fixed at 40 kg including
   restraints. In simulation, parked datums are provided automatically.
   For physical tests, verify sensor contact, zero datums and the rig's
   approved actual-lift range.
2. Open **Pressure Control → D-to-P validation**. Click **Open D-to-P CSV…**.
   The supplied experimental CSV is in the tester's `examples/` directory
   and is an exact copy of the separate 18 December experimental file.
   The original POC table can also be selected manually. The selected file
   is not auto-loaded on restart, copied to output, or applied to POC.
3. Start and end are independent of the calibrated-distance test (defaults
   10 and 30 mm). **Stop at actual FL lift** defaults to 45 mm. It is a hard
   experimental-travel stop, not a tracking tolerance. Confirm the chosen
   limit is within the verified contact range for this setup/load. Existing
   encoder expected-end minus margin and any range check in this armed
   session further constrain the allowed stop. A range check is optional;
   four-point calibration is neither needed nor used.
4. Steps come from **Test parameters → Sweeps** (5 mm through 30, 10 mm
   through 100 and 10 mm above that by default). The optional 15.5 mm point
   represents the previous 15 mm floor-clearance benchmark plus geometric
   margin; the tester's encoder measures lift relative to parked, NOT a
   guaranteed absolute clearance. With defaults there are six ascending
   targets (10, 15, 15.5, 20, 25, 30) and five descending targets. The top
   turning point is recorded once. The test is one cycle, not the pressure
   sweep's N cycles.
5. **Preview commands…** computes the six pressure words for every point
   without network output. Inspect load, range, source and pressure ceiling.
   Invalid tables/ranges or a planned point reaching the pressure ceiling
   are rejected; no pressure is silently clipped. Use an appropriate end
   below the saturation region. Original tables may clamp outside their
   equivalent load grid exactly as POC does (shown in the file summary).
6. Arm when parked and ready, then **Start D-to-P validation sweep**.
   The same controller and slew/dwell/stability/timeout checks apply in
   live and simulated modes. The plan uses the increasing branch on ascent
   and the decreasing branch on descent, without history-dependent blending.
   It computes the target level pose, six contractions, and interpolation at
   (payload + 40) / 6 kg per muscle. No corrections, probe commands, pressure
   ratios, feedback levelling or prior-point carry-over are applied.
   The run advances after the first qualified stable window and dwell, even
   if height/level error is beyond the normal tolerance. Actual-lift stop,
   tilt-limit, negative lift, stale sensor, timeout and transport/storage
   faults still stop or hold using the existing protections. No claim of
   encoder contact is made outside the verified range.
7. After the descending sweep, zero pressure is commanded and a stable
   parked reading is required for completion. **View latest results…** shows
   the settled points, signed mean errors, spreads, plots, mean absolute
   error/RMS and count outside tolerance. The three-point mean uses the
   encoder FL and the existing IMU-derived FR/rear estimates. Save complete
   or partial records using **Save test CSVs…** (unchanged captures-folder
   default), including `pressure_steps.csv` and `full.csv`. **Open saved
   validation results…** displays the latest validation run in a previously
   saved steps CSV. This is review-only; it cannot drive the platform.

The CSV step kind is `dtop_step`, mode `dtop`. Records include
`dtop_file`, `dtop_sha256`, `dtop_geometry`, `dtop_tare_kg`,
`dtop_equivalent_load_kg`, `dtop_stop_height_mm`, `dtop_branch`,
`dtop_contraction_mm_0..5`, the existing pressure words, payload, direction,
roll/pitch, stability and settling time, FL/FR/RC estimates, mean lift,
mean error (achieved minus target), minimum lift and spread.
A tracking miss is not a failed measurement; a missing/unstable sample or
trip is not a settled validation point. The full stream contains transient
errors too; use settled step rows for comparisons.

### POC compatibility and simulator

Live direct validation requires the actual installed
`kinematics.cfg_SuspendedPlatformMdx`, `kinematics.kinematics_V3`, and
`output.d_to_p` modules from the complete checkout. It refuses a missing
live dependency or a changed 40 kg/1000 mm/250 mm convention rather than
silently using another geometry. Standalone offline simulation can use
explicitly labelled reference snapshots of those same v258 modules inside
`dtop_reference/`; these never serve as a live fallback. Original POC
modules/files are not replaced.

Use `--twin --realistic` for the measured-response approximation; basic
`--twin` also supports validation but its arbitrary synthetic plant can
have large errors or reach the chosen hard stop. Neither simulator establishes
live accuracy. The realistic plant was fitted to related capture data, is
limited to approximate response, and cannot identify all independent valve
effects. The experimental table has no per-muscle trim or independently
verified full-load/descending calibration.

See [V24_VALIDATION.md](V24_VALIDATION.md) for the test evidence and precise
file changes.

## v23: measured 0/83 kg simulator and dimension-based levelling

Extract **Platform_Measurement_Tester_v23.zip** directly into an existing
complete POC checkout with prior updates applied. No new runtime dependencies
and no POC runtime, kinematics, D-to-P, Festo communications or ride changes.
See [V23_VALIDATION.md](V23_VALIDATION.md) for measured replay errors,
levelling capture findings and offline test outcomes, including failures.

* **Pressure Control → Test parameters → Levelling → Preferred level spread
  (mm)** defaults to 1.0 mm. The spread is the estimated maximum difference
  of the three lifts relative to the selected inclination datum, using the
  configured geometry. Stop at the first settled observation in tolerance:
  no second probe or extra correction merely to improve that result.
  The prior ±0.1° immediate and ±0.2° timed angular acceptance remain as
  acceptable fallback results, not proof of 1 mm spread. Final manual
  measurements are independently requalified; drift checks remain.
* **Anchor approach ±mm** defaults to 3.0 mm instead of chasing 1 mm at
  every nominal four-point height. Up to 5 mm is configurable. If already
  within the preferred level spread and within the previous ±5 mm approach
  envelope, accept the measured height without further height refinement.
  Actual encoder height, not nominal height, remains the lookup coordinate.
  The highest anchor retains its separate down-only/contact-margin logic.
* During a distance sweep, height and level tolerances remain separate
  (defaults ±1 mm and 2 mm). Once level is in tolerance, a pending second
  trim-axis probe is not sent merely to refine level; the remaining height
  error is corrected, then both criteria are checked again. No reduction
  of the dwell, freshness/stability, contact or pressure bounds.
* The realistic offline model is fitted using both 0 kg four-point streams,
  the 83 kg full stream, and local settled roll/pitch probe differences.
  The separate 0 kg distance sweep remains held out for validation.
  Payload is added mass, not gross mass. Intermediate payload responses
  are interpolated; above 83 kg the model is clamped to the measured
  payload endpoint rather than extrapolating. The shared encoder travel
  is 206.2 mm, measured unloaded; the loaded run reached the pressure
  ceiling at about 176 mm without establishing encoder contact loss.
* The simulator is isolated from network output and cannot validate
  physical calibration/clearance or occupied operation. The unloaded
  model is challenging: four-point completes but full workflows have
  unresolved sweep misses (see report). Do not relax live limits based
  on passing or failing these synthetic tests.

Run the GUI as before:
```bat
python -m tools.platform_measurement_tester --twin --realistic
```
Capture-seeded offline regression can now run for either measured payload:
```bat
python -m tools.platform_measurement_tester.simulator_runner --payload 0 --output sim_0kg
python -m tools.platform_measurement_tester.simulator_runner --payload 83 --output sim_83kg
```
The runner exits 1 if any strict case fails; inspect report.json/report.md.
The unloaded holdout-offset scenario is omitted at 83 kg. For optional
offline refitting use the commands in V23_VALIDATION.md (NumPy/SciPy only
required for fitting). Older model JSONs remain readable by the runner.

## v22: physical calibration replay in the simulator; unrestricted CSV filenames

Extract **Platform_Measurement_Tester_v22.zip** directly into the existing
complete POC checkout with prior updates applied. No new dependencies,
files or changes to pressure-control or simulation algorithms.

- Both physical and simulated calibration captures can be selected in
  `--twin` (including the realistic offline simulator). The distance
  tab identifies when a physical capture is being used in simulation.
  Simulated measurements may behave differently from the original
  physical platform: this is a workflow test, not a physical validation.
- Only physical captures can be selected for `--live`. A simulated
  capture remains reviewable but cannot be activated. The CSV importer
  enforces this restriction independently of the button, rejects mixed
  or unknown measurement sources in calibration records, and revalidates
  the selected source when arming. New simulator recordings still have
  `measurement_source=simulated`, even when seeded by physical data.
  Existing geometry, pressure, contact-range and parked-state checks
  remain unchanged.
- The saved-run browser scans CSV files by their event content, not name.
  Renamed files including `pressure_steps(1).csv` and uppercase `.CSV`
  are discovered. Header/first-record checks skip full streams and
  snapshot exports without reading their complete contents.
  No capture files are modified by browsing or loading them.

## v21: inspect saved runs, then explicitly select the sweep calibration

Extract **Platform_Measurement_Tester_v21.zip** directly into an existing
complete POC checkout with prior updates applied. It replaces the tester
files under `tools/platform_measurement_tester/`. No new dependencies,
runtime/POC changes, or changes to pressure output, levelling, discovery,
distance-sweep movement, or simulator algorithms.

### Review saved data, without connecting sensors

- **Review & Save → Open saved runs…**, or **Pressure Control → Distance
  sweep → Open saved runs…** lists the existing four-point captures in the
  selected folder and its subfolders. The default folder is the enclosing
  POC checkout's `captures` directory, if present; otherwise the working
  directory. Use **Choose folder…** or **Refresh folder** to change or
  refresh the list. Choose **Open CSV…** (or **Open calibration CSV…** on
  the distance tab) to inspect a particular file. The browser discovers pressure-event CSVs by content (v22), not large
  full-stream files. Both scanning and explicit opening support any CSV filename.
- Each four-point run in an event CSV gets its own row: UTC time, recorded
  payload, physical/simulated source, recorded and qualified point counts,
  highest qualified height, file/run ID and complete/partial/not usable
  status. The selected run shows four rows including missing points,
  target/actual encoder heights, roll/pitch, estimated level spread,
  manual top-of-plate measurements and result. Select a point for its
  original result/rejection reason and all six commanded pressures.
- Green preferred and orange acceptable are qualified final readings;
  orange provisional is an initial settled reading only, not a confirmed
  anchor. Failed/invalid/incomplete points are red; pending is grey.
  Qualification shown here is relative to recorded measurements and
  limits, not approval to move the platform under current conditions.
  A partial run with fewer than two qualified anchors is still reviewable.
  Manual top-minus-estimated-lift datum outliers greater than 5 mm from
  the within-run median (at least three comparable measurements) are
  flagged for review; the source data and qualification are not changed.
- Reviewing does not change the active calibration or the Payload field.
  No sensors, arm state or matching payload are needed for read-only
  inspection. A new disk scan/open is available while disarmed or paused
  (not during active movement), avoiding disk work in the control loop.

### Use a saved calibration

1. Select a run and click **Use for distance sweep**. The original loader
   still checks the physical/simulated source, geometry, encoder channel,
   inversion/reference, IMU mapping/target, contact range and pressure
   bounds, qualified anchor count, distinct heights and monotonic FL
   pressure. A readable file need not be compatible with the tester.
2. Confirm that the actual payload and measuring arrangement match the
   capture. If disarmed, the Payload field is updated to the recorded
   value only after confirmation and successful validation. If armed,
   the platform must be parked/idle (zero commanded pressure), and the
   payload must already match. To change loads, park and disarm first.
   No output or motion is requested by selecting a calibration.
3. If offered, optionally include unconfirmed settled readings as
   provisional seeds; No uses only confirmed points. The selected run
   and its applicable constraints are rechecked on arming. A newer run
   in the same CSV cannot silently replace the chosen run.
4. The distance tab names the active calibration separately from the
   preview, with payload, qualified count, sweep range, source and UTC
   date. Arm and start the sweep using the existing controls. Starting a
   new four-point test invalidates the previous selection as before.

### CSV saves

Both **Save test CSVs…** and the individual Review & Save CSV choosers
now start at `<POC checkout>/captures` if it exists, otherwise the current
working directory. The checkout is determined from the installed tester's
location, not the name of the checkout or the location of the config file.
The directory is not created automatically. Choose another destination
if desired.

New exported pressure-test copies retain the timestamp and unique session
ID and append the payload and test type, e.g.
`20261217_114710_32186c_83kg_4point/pressure_steps.csv`.
Individual CSV exports use the same informative prefix; mixed test types
are listed in the name and unknown/mixed payloads are explicitly marked.
Recovery folder names and contents remain unchanged; historical captures
need not be renamed or converted. Duplicate exports get a numbered
suffix, and the same existing nonmoving-state save rules apply.

The new browser supersedes the immediate-load instructions in older
sections of this README. Existing saved CSVs remain supported.

## v20: selected tab width and review while armed (UI-only)

Requires an existing complete POC checkout with prior updates applied.
Extract this ZIP directly into the POC repository root, overwriting the
tester files under `tools/platform_measurement_tester/`. No new files,
dependencies, POC runtime changes or motion/calibration algorithm changes.

- Main tabs, pressure-control subtabs and test-parameter tabs now reserve
  width for the bold selected text plus padding. They scroll rather than
  truncate the label if the window is too narrow.
- **Review & Save** remains selectable while armed. After a four-point
  test, select it to inspect the current session or save individual CSVs,
  without returning to parked or disarming. The existing bundled
  **Save test CSVs…** action is unchanged.
- Exports while armed are available in the same nonmoving states as the
  bundled save; they make point-in-time copies without stopping recording
  or modifying the recovery originals, including while holding a
  completed test. During movement, review remains readable but export
  is disabled. A state or session change while the file dialog is open
  cancels the export. The table refreshes on entering/selecting a session
  and when new events are available at a paused state. Sensor configuration,
  reference imports, and new-session actions retain their existing locks.
- The v19 simulator baseline is retained; controller and simulator model
  are unchanged. All 72 unit/GUI tests passed, and all 17 accelerated
  scenario results exactly match v19 (15 passed, two existing strict
  preferred-tolerance stress misses).

## v19: continuous range discovery, downward response and clearer tabs

Extract this ZIP over the existing POC checkout; it replaces the tester
directory, not the runtime or D-to-P curves. Both **Range check** and
**Start 4-point levelling** now use the same continuous discovery.

1. From a verified parked datum, raise equal pressure on all six channels.
   Record first lift at 1 mm without stopping. Keep the low-clearance
   region (at least the first 30 mm, or the configured Low height if greater)
   slow for useful provisional low-range pressure seeds.
2. Use the fast Travel slew through the middle of the range, then the
   Discovery slew within 30 mm of Expected end (or the larger configured
   end band). There are no intermediate stationary checkpoints.
3. Stop ascent at the pressure ceiling (default 6000 mbar) or when the
   encoder span is within the configured flat threshold over 1.25 s,
   despite at least 50 mbar of actual command increase after lift onset.
   Hold the last command briefly (1.5 s) to observe residual motion.
4. Descend at the Discovery slew, without an upward retry. A drop of at
   least 1 mm (or three times the configured flat threshold, if larger),
   sustained for 0.25 s, confirms that the encoder responds again.
   Track the maximum observed height even if it rises during initial
   descent. This is evidence of response, not independent proof of
   physical contact or the platform's absolute maximum. Stop and report
   a fault if no response is found within a 2000 mbar decrease and
   a brief wait (up to 5 s). If no lift occurred, report the limited
   range instead.
5. Return quickly to parked, slowing in the final 30 mm. In the
   four-point workflow, wait for fresh stable parked readings and then
   automatically approach the first target. The four targets still use
   the configured Low height and the observed endpoint/contact margin.
   Fine approach and levelling retain their existing bounds. The fourth
   point seeks once, then only steps down for height recovery if needed.
6. Record manual measurements, continue, and save as before.

Default pressure rates remain 900 mbar/s travel, 300 mbar/s fine and
100 mbar/s discovery. Existing configured rates, pressure ceiling,
measurement tolerances and parked verification remain applicable.
The mid-range moving pressure/height trace is provisional only; the
first three target seeds use conservative height offsets and the fourth
seed is capped by the observed descending response pressure. Retain only
stationary qualified four-point measurements as calibration anchors.
CSV columns are unchanged; discovery events are `scout_onset`,
`scout_ramp`, `scout_peak`, `scout_recontact`, `scout_end` and
`scout_parked` (four-point mode). Peak/response samples are provisional;
the endpoint column records the maximum, not the descending sample.
Previous CSVs retain their existing loader behaviour.

Selected main tabs, pressure sub-tabs and test parameter tabs are now
bold dark blue with pale blue background and blue underline.

### Offline regression

71 unit/GUI tests pass. 15/17 accelerated model scenarios pass, the same
two strict preferred-tolerance stress misses as v18 (hysteresis and
coupled). All 43 distance targets using newly captured anchors meet
preferred tolerance (worst absolute error 0.907 mm, spread 1.667 mm).
The model and tolerance criteria have not been changed.

| Simulated workflow | v18 | v19 |
|---|---:|---:|
| Discovery and parked return before Level 1 | 150.6 s | 69.1 s |
| Standalone range check | 76.35 s | 69.1 s |
| Four-point calibration including parked returns | 407.35 s | 385.7 s |
| Four-point + full distance sweep | 1209.2 s | 1256.65 s |

Provisional moving seeds can require more corrections and settling, so
the combined test is not necessarily faster. The nominal model reached
the 6000 mbar ceiling rather than stopping at an earlier plateau.
These results are simulator evidence only; neither new discovery
behaviour nor the existing travel rates have been validated on the
live machine. Review the configured rates and bounds before live testing.

## v18: discovery-first calibration and fast bulk travel (historical release)

This changes the commissioning tester only; no POC runtime or D-to-P curve
updates. Extract over an existing complete POC checkout with previous
updates applied.

### Workflow for each payload

1. From a verified parked datum, arm and click **Start 4-point levelling**.
   The confirmation covers the full initial discovery, return to parked,
   and automatic first measurement approach.
2. The tester raises all six equal pressures until the first observable
   lift of at least 1 mm, stops and settles. Both provisional onset
   (`scout_onset`) and first settled lift (`scout_min`) are logged.
3. Continue to the low-height stationary checkpoint and approximately
   75 mm further checkpoints as needed. Fast intermediate ramp data
   remains provisional. Stop at an established settled plateau or the
   configured pressure ceiling. Distinguish an early plateau or ceiling
   from near-end contact loss/equilibrium.
4. Calculate four targets between **Low height** (20 mm by default) and
   the smaller of the observed endpoint and Expected end, minus two
   contact margins (with at least 1 mm additional approach headroom).
   205 mm expected end and 5 mm margin yield a 195 mm upper target if
   the observed range is sufficient. Do not treat the 1 mm FL onset as a
   levelled-clearance anchor.
5. Automatically return to zero pressure. Wait for fresh stationary
   parked-datum measurements before approaching Level 1. A hold, fault
   or failed parked verification prevents this automatic restart.
6. Travel to the four heights in ascending order using stationary scout
   knots and previous differential trims. Refine height and level with
   the existing small pressure increments, settle and record manual
   measurements. Click **Continue to next height** for levels 2–4.
   At the fourth point the existing downward-only height recovery
   remains in effect: no upward chasing after the initial approach.
7. After recording the fourth point, click **Return to parked position**.
   Verify parked before a further test. Keep the established calibration
   or export the CSVs.

The independent Range Check uses the same discovery state machine but
omits the intermediate calibration checkpoints. It records onset and endpoint
and returns automatically to parked, without modifying existing calibration.

### Pressure rates (Test parameters)

| Setting | Default | Use |
|---|---:|---|
| Travel slew | 900 mbar/s | Bulk mid-range discovery, initial travel between calibration points and bulk return |
| Fine slew (previous Slew) | 300 mbar/s | Final approach, small common-pressure adjustments, roll/pitch probes, high-point backoffs |
| Discovery near end (previous Discovery slew) | 100 mbar/s | Initial onset, near upper range, stationary plateau-check increments |

Bulk travel is the greater of the travel and fine settings; the near-end
discovery rate is capped at the fine rate. A level seek reverts to fine
rate when within 15 mm of target or 300 mbar of its command vector.
An upward seek freezes the in-flight vector when the live target is
detected, then settles/refines. Discovery slows at least 30 mm before the
configured expected endpoint; return slows at 30 mm measured lift or
300 mbar remaining on any channel. Missing or suspect samples disable
fast travel. Existing pressure and inclination limits, hold/fault
behaviour, dwell, tilt probe sizes and correction bounds are retained.
No automatic upward movement following discovery until the zero-command
return has fresh stable parked readings.

These rates are commanded pressure changes, not platform velocity or an
independent safety function. **900 mbar/s is a simulator-tested starting
value, not a rate validated on the live platform.** Confirm the rates,
test conditions and independent protective measures before a live run;
reduce Travel slew if necessary. Existing configs retain their fine and
endpoint discovery settings; the new travel setting defaults to 900 and
is saved normally. Simple-twin defaults remain accelerated.

The saved calibration loader recognises the new discovery event structure
and uses the settled knots, with the final provisional parked deadband
sample if available. Earlier CSVs retain their legacy reconstruction rules.
CSV columns are unchanged. Events include `scout_onset`, `scout_min`,
`scout_end`, `scout_parked` and the existing calibration events.

The bundled simulator model has **not** been changed. The baseline report
now includes actual virtual pressure-movement time, fast movement time,
maximum command rate, discovery and level milestones and simulated duration
comparison against v17. The comparison uses the same fitted plant but
different controller sequencing/rate settings.

Baseline results with the default settings (71 unit/GUI tests passed,
15/17 accelerated scenarios passed; the same two strict preferred-tolerance
stress misses as v17):

| Simulated workflow | v17 | v18 |
|---|---:|---:|
| Standalone range check | 132.0 s | 76.35 s |
| Four-point calibration including parked returns | 446.9 s | 407.35 s |
| Four-point + full distance sweep | 1325.25 s | 1209.2 s |

The fresh-anchor sweep achieved 43/43 preferred points with maximum
absolute height error 0.982 mm and estimated level spread 1.597 mm in
simulation. Settling, not just moving time, determines actual duration.
No physical-platform test has been performed with these new rates.

## v17: realistic offline simulator and accelerated regression (historical release)

Extract the ZIP over the root of the POC checkout. This release adds an
offline empirical test plant; it does **not** alter the live pressure
Controller, live valve transport, distance algorithm or existing simple twin.

### Run the simulator interactively

From the POC root, using the tester's usual Python environment:

```bat
python -m tools.platform_measurement_tester --twin --realistic
```

Use the standard Pressure Control tabs to arm, range-check, run four-point
levelling, record manual heights, return to parked, and run a distance sweep.
The banner identifies the simulation; no COM ports, TCP or EasyIP endpoints
are opened. The Fill simulated manual heights button uses underlying model
height/attitude rather than the clipped encoder or noisy IMU. Sensor data is
recorded normally and marked simulated; output_mode identifies the scenario.
Physical calibration CSVs remain rejected by the GUI in simulation, and
simulated CSVs remain rejected in physical mode.

The existing `--twin` behaviour is unchanged. Realistic mode has its own
settings/recovery directory (default `.platform_measurement_tester_realistic_twin.json`
in your home directory; custom `--config` gets a `_realistic_twin` suffix).
It starts with normal live-style test timings, not the fast simple-twin
defaults. Realistic mode cannot be combined with `--live` or `--twin-ip`.

Choose a stress scenario with, for example:

```bat
python -m tools.platform_measurement_tester --twin --realistic --scenario slow
python -m tools.platform_measurement_tester --twin --realistic --scenario encoder-drop
```

| GUI scenario | Behaviour |
|---|---|
| nominal | Fitted unloaded response; nonlinear height, roll, pitch, pressure-reversal memory, lag and creep |
| slow | Slower settling and greater creep |
| hysteresis | Wider reversal deadband |
| coupled | Weaker, cross-coupled trim response |
| contact | Encoder loses contact at 185 mm; re-engagement hysteresis |
| noise | Deterministic additional sub-millimetre/angle noise |
| holdout-offset | Low-range lift/tilt residual from second physical capture, fading to zero at 30 mm |
| encoder-drop / imu-drop | Stops the corresponding stream 8 seconds after first nonzero pressure |
| inverted | Deliberate reversal of encoder sign |

Restart the simulator to reset injected faults, history and random seed.
No readback is supplied, matching the advisory/unavailable pressure monitor.

### Run accelerated tests before using the platform

The runner executes the same `Controller` with a virtual clock, 50 ms
pressure slew increments, sensor history, synchronisation and stationary
windows. It uses no GUI, connections, COM ports or external dependencies.
Real settings are retained; virtual time advances without waiting in real time.

```bat
python -m tools.platform_measurement_tester.simulator_runner --scenario all --output simulator_results
python -m tools.platform_measurement_tester.simulator_runner --scenario low-sweep --output low_test
python -m tools.platform_measurement_tester.simulator_runner --scenario calibrated-sweep --output fresh_test
python -m tools.platform_measurement_tester.simulator_runner --scenario all --output retest --compare simulator_results/report.json
```

The full suite covers manual movement and return, a single pressure cycle,
range check, four-point test, a full sweep using freshly recorded anchors,
independent short and full sweeps seeded from the captured calibration,
slow response, stronger hysteresis, weak coupling, noise, measured holdout offset, early contact loss,
encoder/IMU loss, inverted encoder and operator hold.

A physical capture-derived calibration fixture is embedded as **offline-only**
seed data (two confirmed points and monotonic provisional points from the
same run). It is not installed as a live calibration and does not bypass any
GUI CSV validation. Independent fixture cases still run if the new four-point
test fails. The chained case uses only its newly measured anchors.

Optional `--settings path.json` takes tester pressure settings and averaging
window from a saved settings file. The fixture regression requires 0 kg and
the original zero inclination target and compatible pressure/range settings.
It uses the 800 mm × 1100 mm measurement geometry. Low-sweep stress cases
end at 30 mm; pressure-sweep runs one cycle; other distance cases use the
configured end (Auto by default). `--limit-s` sets a virtual time budget per
case. `--help` lists all choices.

Outputs:
- `report.md`: readable per-case pass/fail.
- `report.json`: detailed metrics, model hash, full settings, previous/current
  comparison if requested.
- `events.csv`: settled/adjustment/fault events, target and measured height,
  tilt, command words, estimated spread, model true height and contact flag.
  This is a runner diagnostic format, **not** a calibration import CSV.

A preferred pass requires every distance point to meet the configured
height and level bounds, and successful return to parked. A point classified
as merely acceptable by the controller is intentionally a runner failure
against the stricter preferred criterion. Injected faults pass only when
the expected fault/hold occurs and pressure words stay unchanged afterwards.
The default all-scenario command returns exit code 1 if any case fails.
Use the report rather than treating this as a launcher error.

### Data provenance and limits (historical v17–v22 model)

The prior bundled JSON was a first-pass fit from the 16 December 2026 unloaded
4-point stream (session 20261216_122512_b4fb4c), checked independently against
the later distance-sweep stream (20261216_132041_ee5481). Source hashes,
fitted coefficients, fit parameters, fixture anchors and measured errors
are included. The raw captures are not duplicated in this ZIP.

The fitted variables are sensed FL lift and parked-reference roll/pitch;
inputs are six **commanded** pressures, projected onto the two tested trim
patterns. The model has segmented pressure response, reversible and
hysteretic components, fast response plus slow creep. At the measured
206.2 mm plateau the encoder stops increasing independently of the model's
underlying platform movement; it re-engages when the platform descends.
The true height past that point is extrapolated and not measured. Venting
at zero pressure uses a synthetic faster decay to approximate floor contact.
The load correction (3 mbar/kg) and stress factors are illustrative, NOT
fitted or verified with ballast. The automated fixture cases are unloaded.

Runtime replay error (RMSE, duplicate host timestamps deduplicated and
resampled at 5 Hz):

| Source | Lift | Roll | Pitch |
|---|---:|---:|---:|
| Fitting run | 1.54 mm | 0.046° | 0.088° |
| Independent later sweep | 2.62 mm | 0.051° | 0.491° |

The holdout pitch error is substantial (about 9.4 mm across 1100 mm for a
0.49° pitch error alone). This model is useful for exercising logic and
finding regressions, not certifying 1–2 mm real-platform performance or
generating live D-to-P curves. In particular, the nominal model does not
reproduce the exact third-step failure of the recorded physical run. The separate
`holdout-offset` stress scenario uses observed mean low-height residuals from
that session; this is deliberately no longer an independent validation and
does not guarantee reproducing that individual failure.
Other payloads need real measurements; no proposed simulated coefficients
are changes to live control.

To refit when new captures are available, use an environment with NumPy and
SciPy installed (only necessary for fitting):

```bat
python -m tools.platform_measurement_tester.fit_simulator path/to/training/full.csv path/to/holdout/full.csv path/to/training/pressure_steps.csv
```

The fitter is currently specific to the 0 kg, inverted FL encoder and
X,Y,Z IMU captures. Keep independent sessions for fitting and validation.
It overwrites simulator_model.json by default; use `--output` to preserve
the previous model. Compare reports generated with the same model hash
and settings for meaningful controller regression comparisons.

The v17 baseline (superseded in the bundled `simulator_baseline` directory by v18) ran in 17.24 seconds
and passed 15 of 17 cases. Nominal calibration + sweep achieved 43/43
preferred points up to 192.67 mm (worst height error 0.995 mm; worst estimated
spread 1.82 mm). The capture-seeded full sweep achieved 43/43 preferred points
up to 195 mm. Hysteresis and coupled-response stress cases completed but
had respectively one and two merely acceptable points (height errors up to
1.90 and 1.74 mm), so failed the strict preferred criterion. These are useful
regression baselines, not reasons to relax the real tester settings.

Run the unit tests (69 passed in v17):
```bat
python -m unittest discover -s tools/platform_measurement_tester/tests -v
```

## v16: recording timestamp collision fix

Distinct encoder/IMU samples can share the same host timestamp. A recording
now checks per-sensor arrival counters instead of host timestamps to decide
whether the current sensor pair is new. A timer tick with no new data still
does not generate duplicate rows, and loss of freshness is recorded only once
until another observation arrives. CSV fields, timestamps, averaging,
pressure control and calibration algorithms are unchanged. The full stream
remains a GUI-tick-level record of the latest available sensor pair, not a
lossless recording of every device frame.

Regression tests force identical host timestamps, including a history reset
and stale-to-fresh transition, so this Windows-reported failure can be
reproduced independently of the operating system clock.

## v15: calibration and distance-sweep corrections

Extract the tester ZIP over the root of an existing complete POC checkout
with prior updates applied. No runtime D-to-P curves are installed.

* Test parameters → Sweeps: Start defaults to 10 mm, End to Auto (0).
  Choose 10–30 mm for a short low-range test, or identical start and end
  for one point. The effective upper limit is the smaller of the selected
  data range and the contact ceiling less another margin (at least 1 mm).
  The fourth target also reserves this extra space below the ceiling.
* From parked, load pressure_steps.csv for the same setup and payload.
  The default uses only confirmed points. Where initial stable level_result
  rows survived a later drift or failed recording, the loader can offer
  them as provisional interpolation points. **No** keeps confirmed-only
  limits. **Yes** may extend the sweep; provisional estimates are not
  verified heights. At least two confirmed points are still required.
  The source in the event log indicates provisional use. No auto-motion
  occurs at import. A partial in-session test can also supply two or more
  qualified points after return to parked. To recover provisional points,
  save and reload the event CSV.
* Initial levelling and final manual observations are separate. A changed
  measurement requiring recheck is saved as manual_drift, not an anchor.
  Check manual entries before recording again. Skip records current stable
  sensor data without manual heights. No automatic trim during measurement.
* Lower-range estimates exclude the second ascent. The two tilt probes
  are used for a trim before lift corrections can discard their response.
  The controller bounds the local pressure slope, adapts to measured lift
  response and carries half of a successful correction to the next point
  in the same direction, capped by Max trim step and Max trim.
* On a failed distance point, inspect the displayed errors and Save test
  CSVs. The existing limits still stop the test. No automatic restart.
  Simulation and replay cannot establish the actual achievable accuracy.

## v14: encoder range check

In **Pressure Control → Pressure**, arm from the verified parked position
and select **Range check**. The test ramps equal pressures on all six channels
(no sweep ratios or levelling correction) using the existing upper-range
discovery slew, pressure step, ceiling, expected endpoint, endpoint band,
plateau threshold and dwell/settling settings. It checks for a settled plateau
at successively higher pressures, or stops at the pressure ceiling if the
endpoint cannot be established. The existing measurement, inclination and
anticipated-range checks still apply.

The last observed endpoint height, pressure and reason remain visible while
the test returns to zero pressure and after it finishes; the tester stays
armed. The encoder must indicate a stable parked datum before automatic
completion. Hold / abort and Return to parked position operate as usual.
An early plateau or pressure ceiling does not establish the sensor endpoint;
even a near-end plateau can be platform equilibrium rather than loss of
contact. Confirm the measuring rig permits the follower to disengage freely.
The range result is informational: it does not change the configured travel
limits, pressure mapping or saved/loaded calibration.

Use **Save test CSVs** to retain the trace and endpoint. The existing CSV
schema is unchanged; range-check rows have pressure_mode=range, with the
endpoint in the scout_end event and return in the final event. They are not
four-point calibration anchors.

## v13: Pressure Control workflow (UI-only)

Pressure Control has three subtabs, all operating on the same armed controller:
- **Pressure** — manual valve targets and pressure-sweep ratios; apply manual
  pressures or start a pressure sweep.
- **4-point calibration** — start or continue levelling; view the four targets,
  measured lifts and whether results are awaiting recording or recorded; enter
  manual floor-to-top heights or skip manual measurements.
- **Distance sweep** — load a saved calibration CSV or use the current
  four-point test; see the available anchors, source, range, step settings,
  progress, adjustment count and height error; start a levelled distance sweep.

The Festo endpoint, payload, Arm / Disarm, status, live lift/angles/level
spread, last-sent pressures and optional readback are common to all three.
Save test CSVs, Hold / abort and Return to parked position also remain
visible on every subtab. Changing subtab does not start, stop or change a
test. The original overall progress colouring remains in place.

**Test parameters** is now divided into General, Levelling and Sweeps tabs.
Existing settings, bounds, defaults and storage keys remain unchanged.
The distance range remains 10 mm to the highest qualifying height; the
displayed range is not editable in this UI revision. No pressure-control,
calibration, safety-guard or CSV schema changes in v13; v12 files and saved
calibration CSVs remain compatible under the original validation rules.

## v12: quicker sensor startup (UI-only)

With a successfully loaded settings file containing both serial sensor ports,
the physical tester opens a sensor startup dialog automatically. Click
**Connect both sensors**, wait for fresh, stationary data, confirm the parked
position and click **Zero both sensors**. The displayed encoder position and
mapped roll/pitch switch to lift and relative angles after zeroing.
Connection failures appear by sensor; retrying connects only missing ports.
**Continue to tester** opens Pressure Control in live mode or Capture in
measurement-only mode when both datums are ready; otherwise it opens Setup.
The dialog can also be dismissed with its close button. Setup and the
individual connection/zero controls remain available. No startup dialog in
twin mode, TCP encoder mode or without both saved serial ports.

The dialog reuses the existing connection, freshness and zeroing routines.
It does not arm or change pressure control. The window version is now 12.0.0
(previous v10/v11 releases incorrectly retained 9.0.0).

## v11: calibration file picker

**Load calibration CSV…** now opens Qt's non-native file chooser, parented
to the main tester window, instead of the Windows-native picker. It starts
in the last selected CSV folder or the most recently saved test folder
during this session. Successful loads show the anchor count and range in
bold green. Cancelling or a dialog/import error reports the outcome;
errors also display a message box. A failed or cancelled selection does
not replace the previously loaded calibration. The loading and motion
algorithms are otherwise unchanged.

## v10: load saved calibration for distance sweeps

On the Pressure Control tab, **Load calibration CSV…** accepts an earlier
`pressure_steps.csv` (including a partial test). There is no need to repeat
the four-point test or stay armed between sessions.

1. Set Payload to the actual test load and check Setup and Test parameters.
2. Load the saved `pressure_steps.csv` while disarmed, or while armed and
   idle at zero pressure. The file is read without requesting motion.
3. The status shows the number of usable anchors and usable distance range.
   Hover for the filename and run ID. The latest recorded four-point run
   in the file is used; different runs are never combined.
4. Arm if necessary, confirm parked position, and start the levelled
   distance sweep as before.

Two distinct, stable, qualified (preferred/acceptable) recorded heights
are sufficient. Missing manual readings are allowed. The sweep stops at
the highest qualified height within recorded/current contact limits, not
the intended fourth height. The low discovery data is reused for the
low-height seeds; if absent, a rough parked-zero to first-anchor seed is
used and the existing feedback still checks actual height. There is no
extrapolation beyond the upper anchor.

The selected calibration is rechecked when arming again, including payload,
sensor source (physical/twin), FL encoder channel/sign, axis mapping,
recorded geometry if available, level-reference angles and pressure bounds.
The operator must confirm the physical setup is unchanged; loading is not
proof that it is. A new four-point test clears the loaded selection;
a distance-test fault invalidates it. Reload explicitly if appropriate.
The CSV output includes `calibration_source` (folder/file/run) alongside
`calibration_run` to distinguish imported values from in-session results.
No POC, pressure-sweep or levelling algorithm changes.

## v9: highest point approaches from below and backs off only

Point 4 has a separate height-control sequence. It makes one initial
pressure seek to the nominal highest target, stopping further increases
when the live FL encoder indicates the target. If it overshoots into
the contact margin (or a settled reading is above the nominal target
plus 1 mm), it reduces all six pressures from the *last transmitted*
vector in the configured pressure-step increments. Each downward
step settles before another is requested. The settled reading must
be below the contact margin, with at least 0.5 mm extra headroom, and
above the previous measured anchor by more than 0.5 mm. This is
evidence of return to the usable encoder range, not independent proof
of physical contact.

If the seek undershoots, accept that lower valid settled height rather
than increasing common pressure to chase the original target. After
the downward recovery, fix FL pressure and level with the other five
muscles using the usual bounded differential trims. If trimming
raises the reading back out of range, interrupt the trim, step down
again and re-establish the levelling base. The FL pressure never
increases after the initial seek. The original nominal target and
actual measured height are saved separately; the lowered measured
height is the calibration anchor.

The recovery is bounded to 12 downward increments (normally 100 mbar
each), the nonnegative pressure floor and the existing sensor freshness,
tilt, settle and anticipated range checks. If no distinct in-range
height can be established, stop and save the previous points with
**Save test CSVs…**. Automatic descent is permitted only while actively
seeking or levelling, never while waiting for manual measurements or
after Hold/abort. The distance sweep uses the actual qualified upper
anchor, not the original target. No changes to levels 1–3, distance
control, or pressure-sweep algorithms.

## v8: save incomplete tests directly

On Pressure Control, **Save test CSVs…** is enabled when a recording
exists and the test is held, faulted, awaiting manual measurements or
continuation, completed, idle or disarmed. It is disabled during
automatic movement and settling. To save a partial run, press
**Hold / abort test**, then **Save test CSVs…**, and select a local
destination folder. Both available CSVs (`full.csv` and
`pressure_steps.csv`) are copied into a dated session subfolder.
Repeated saves create separate subfolders, not overwritten copies.
The app confirms the exact path. The recovery log stays open and
unchanged while armed; the copy is a snapshot as of the save.
The original pressure commands, test state and calibration are not
changed by saving. A normal Disarm now opens Review & Save automatically.
Saving or holding does not make the platform physically safe.

Existing recovery files can also be copied directly in File Explorer;
the default live recovery root is
`%USERPROFILE%\.platform_measurement_tester_recovery`. Custom config
paths have a corresponding recovery folder beside the config.

## v7: prominent four-point levelling progress

The existing Level x/4 progress text is now bold orange while discovering,
moving, settling or levelling. It becomes bold green when a preferred
(±0.1°) or acceptable (±0.2°) result is ready for manual measurements,
and red for an unsuccessful result or test fault. The result colour
remains after recording until the next movement or return to parked.
Colour indicates test/result status, not a safety or access signal.
The pressure controller, criteria, workflow and CSV format are unchanged.

## v6: historical four-point levelling without a preliminary full sweep (superseded by v18)

The first 20 mm levelling and manual measurement now happen **before**
upper-range discovery. Set **Discovery slew (mbar/s)** in Test parameters
(default 100; limited by the ordinary command slew). This is a separate
controlled pressure ramp, not a height-rate setting. The pressure step
still determines ramp logging intervals and settled endpoint-check
increments. There is no minimum dwell between intermediate ramp increments;
the low target, suspected plateaus, endpoint checks, actual test positions
and levelling corrections must still settle. The low target is detected
from live encoder readings; the final height may differ after settling/trim.

After recording point 1, select **Continue — find upper range** and confirm.
The tester retains its differential pressures, discovers the endpoint,
then reduces pressure directly to point 2 and checks encoder recontact.
Points 2–4 are then measured and levelled, carrying the preceding trim
forward as the starting vector. There is no intermediate parked return.
As before, moving/disengaged readings are not qualified calibration points.
The final parked return and distance sweep remain unchanged.

## Full-range levelled distance sweep (introduced in v5)

**Purpose:** collect measured pressure-versus-height and inclination data to
recalibrate the ground-loading platform across the usable instrument travel,
with extra samples around the 15 mm floor-clearance setting. This collects
calibration evidence; it does not change POC or generate production D-to-P tables.

### For each payload

1. Enter the actual payload, verify the FL encoder and IMU, and establish
   zero at the **parked position**. The 800 mm front spacing and 1100 mm
   front-midpoint-to-rear spacing are prefilled: FL (0,400,0), FR
   (0,-400,0), RC (-1100,0,0), mm. Verify the points correspond to the
   physical measurement locations. Existing saved geometry takes precedence.
   Confirm the configured IMU level target independently; a parked datum
   is not necessarily a level surface. Check pressure, tilt, travel and
   timing limits in Test parameters. Use the actual usable encoder range
   (205 mm is the original example; change **Expected end** if using a
   different verified instrument). Use the approved unoccupied commissioning
   arrangement and independent physical safeguards described below.
2. Arm, run **Start 4-point levelling**, and record all three actual top
   heights at all four points. The app retains each qualified settled
   six-channel pressure vector and its measured FL lift.
3. At the end of the four-point test, click **Return to parked position**.
   Stay armed for immediate use, or save the CSV and load it in a later
   session using **Load calibration CSV…**. Wait for idle and confirm the
   parked position.
4. Press **Start levelled distance sweep** and confirm. It automatically
   steps 10, 15, 20, 25, 30 mm; every 10 mm to 100 mm; then every 10 mm
   to the highest qualified measured lift (also limited by the contact
   ceiling, with additional 1 mm headroom). It includes the last qualified
   endpoint even if not on the grid. The three step sizes are configurable.
   Descending points omit a redundant second top point and conclude with
   a zero-pressure return. A 198 mm endpoint yields 43 nonzero distance
   points total. There are no manual measurement pauses during this sweep;
   the exclusion area must remain clear throughout.
5. Wait for a stable zero-pressure return and confirm the physical parked
   position. Repeat **Start levelled distance sweep** if time permits,
   without changing load or datums. Then, if useful, perform the conventional
   pressure sweep (which retains its original independent cycle count).
6. Disarm, select the current session in Review & Save and export the
   **pressure steps** CSV and **full** CSV. Keep both for analysis. Start a
   new armed session and repeat the anchor test for the next payload.

### How the distance sweep works

- At least two distinct qualified (preferred or acceptable) anchor results
  are needed, from an in-session test or a loaded saved CSV
  (including an incomplete test). Seeds are
  interpolated piecewise between measured heights. For 10/15 mm below the
  first nominal 20 mm anchor, the ascending discovery checkpoints
  supply approximate common-pressure seeds ending at the measured first
  point, and differential corrections are tapered toward parked zero.
  Intermediate ramp values are provisional, not stationary calibration
  measurements. The distance-sweep feedback verifies and corrects the
  seeds; no calibration accuracy is inferred from the ramp itself. If
  the highest anchor failed, by default the sweep ends at or below the highest qualified one,
  not the unverified range. A saved calibration can be loaded across disarm
  or app restarts with the same actual payload/setup. A new four-point
  test or distance-test fault invalidates the active calibration.
- For each settled point, verify FL height and the estimated level spread
  (max-min lift differences at FL, FR, RC relative to the IMU target).
  The defaults are 1 mm height target, 2 mm estimated level spread.
  When necessary, adjust common pressure for height and use the existing
  two-axis differential probe/trim routine for tilt; check height again
  after each trim. No pressure change bypasses the existing maximum
  pressure, slew, contact-range, negative-lift, stale-data or tilt checks.
  Adjustments relative to the per-point seed are bounded by Max trim.
- On descent, qualified ascending results seed corresponding heights and
  feedback adjusts for hysteresis. The intended height direction is logged;
  local feedback corrections can reverse individual pressure changes.
  A point with height error no greater than 2 mm and level spread within
  the set target is accepted. A near miss is marked **outside tolerance**
  (not accepted) and preserved; the sweep stops if the height error exceeds
  5 mm, estimated spread exceeds 5 mm, or either angular error exceeds
  0.2 degrees at the end of bounded correction attempts. The ordinary
  sensor/contact/pressure faults still stop the sequence. The four-point
  qualification uses its existing 0.1/0.2-degree thresholds.
- No extrapolation above the selected range (including explicitly accepted provisional estimates).
  The program does not infer all six DOFs or create production D-to-P curves.
  Measured lift and IMU angles can later be mapped to actuator contraction
  with the platform kinematic model and explicit assumptions about
  unmeasured surge/sway/yaw. Manual checks remain the independent evidence
  for geometric level accuracy. Do not infer an accurate physical
  clearance solely from the IMU or simulator.

### CSV analysis

The existing `pressure_steps.csv` now contains `distance_adjust` (every
settled seed/adjustment) and `distance_step` (final result for each target).
Filter final results on `kind=distance_step`, `pressure_status=preferred`
or `acceptable`, `measurement_source=physical`. Do not silently treat
outside-tolerance rows as measured target heights. Use actual
`encoder_height_mm`, not the target, and group by payload,
`pressure_test_run`, and `pressure_direction`. `calibration_run` links
distance rows to the preceding four-point test. The six
`command_mbar_0` through `command_mbar_5` are the final sent words;
`distance_seed_mbar_0` through `distance_seed_mbar_5` preserve the initial
vector. Source, corrections, target/actual height error, estimated level
spread, count of adjustments, and manual/encoder height spread are also
recorded. `parked_contact_mm` is the new name for the offset; the legacy
`seated_contact_mm` CSV column and `seated_contact` settings key remain for backwards compatibility.

Pressures from simulated data must never be used as physical calibration.
The twin model alone was used for automated verification; live operation
has not been verified on this hardware. No production runtime or POC
pressure table is changed by this release.

### Installation (Windows)

Extract `Platform_Measurement_Tester_v9.zip` into the existing POC repository
root, replacing the v8 files under `tools/platform_measurement_tester/`.
This is a full package, not a delta. For measurement-only use, it can also be
extracted into an empty directory. Live operation requires an existing
complete POC checkout with prior updates applied, including Pose Sender's
`output/fstlib/pose_sender_logic.py` and `easyip.py`. Existing tester settings
are compatible (the new discovery-slew parameter has a default) and no additional Python dependencies are required beyond POC
and v2 dependencies. From the extraction root:

```powershell
py -3.11 -m pip install -r tools/platform_measurement_tester/requirements.txt
py -3.11 -m tools.platform_measurement_tester
```

To enable live direct-pressure control (explicit Arm still required):

```powershell
py -3.11 -m tools.platform_measurement_tester --live
```

Select Ground-Loading Platform in POC and initialise its local config first.
Live Arm checks `poc_config_local.json` for `platform_v2` and approved
`festo_valve0_side.platform_v2 = "right"`. The current CAD/channel mapping
identifies valve 5 as FL and valve 0 as FR. Verify this physically.
Default Festo target is 192.168.0.10, UDP 995; edit the IP before arming.

Use another Python 3.10+ interpreter if preferred, consistently for installation
and launch. On Linux use `python3` instead of `py -3.11`; grant your account
normal serial-device access if needed.

Settings are stored only when **Save settings** is pressed, in
`~/.platform_measurement_tester.json`. Use an independent settings file with:

```powershell
py -3.11 -m tools.platform_measurement_tester --config measurement_config.json
```

No production configuration, firmware, Pose Sender, or runtime files are modified. Software
datums are deliberately not persisted across app restarts.

## Twin / no-sensor workflow test

To rehearse the software from the repository root without connecting any
physical equipment, run:

```powershell
py -3.11 -m tools.platform_measurement_tester --twin
```

This starts in **Pressure Control**, with both simulated sensors running and
the parked zero datums already set. No serial ports, sensor TCP connections,
or Festo UDP sockets are opened. The pressure commands go to an in-memory link.
The exact same pressure state machine, stability windows, plots, settling checks,
contact-limit logic, levelling procedure and CSV writer are used as in live
mode. Readback remains unavailable (advisory).

To see the outgoing six pressure words in a separate digital twin, start the
twin's EasyIP/Festo emulator and pass its numeric IPv4 address, for example:

```powershell
py -3.11 -m tools.platform_measurement_tester --twin --twin-ip 127.0.0.1
```

Use the **actual emulator IP** if it is on another computer on the development
LAN (e.g. 192.168.1.50). Network mode requires the existing POC EasyIP and
Pose Sender libraries described under Installation. It sends the same six
EasyIP pressure words to UDP port 995 that Pose Sender uses. Confirm the target
is an isolated emulator, never physical valves. Only loopback and unicast
192.168.1.1–254 addresses are accepted; the normal hardware subnet
192.168.0.x is rejected. The endpoint is locked to the command-line value;
settings cannot redirect it. If the visual twin accepts only a different
telemetry format (such as POC_TWIN pose JSON), it needs an EasyIP input adapter;
this flag does not implement that adapter.

**The synthetic readings respond to the last transmitted pressure words, not
to an external twin's measured pose or pressure readback.** The deliberately
simple test plant has an initial deadband, rising height, a 205 mm contact-loss
plateau, and coupled roll/pitch response to pressure differences. No calibrated
geometry, real load response, D-to-P curves, dynamics, sensor accuracy, or
clearance is asserted. The payload field is recorded but does not alter this
fictional model. All readings, including the generated manual heights, are
for workflow testing only.

### Suggested rehearsal

1. Verify the permanent yellow TWIN banner, Setup readouts and Capture plots.
   Simulated raw encoder readings decrease as lift increases; corrected
   readings increase. Sensor settings are locked in this mode.
2. Enter a sample payload if useful. Press **Arm** and confirm the simulation.
   The recording begins as usual.
3. Set all six manual targets to 2000 mbar, press **Apply manual**, and wait for
   the settled reading (approximately 48 mm for the synthetic model). Return
   to floor.
4. Start **pressure sweep**. The first-run twin parameters use one cycle,
   250 mbar steps, 0.5 s averaging, 1 s dwell, 10 s settling timeout and
   6000 mbar/s command slew and 500 mbar/s discovery slew so a rehearsal
   finishes quickly. These are twin
   settings, not recommendations for live operation. The ordinary limits
   and contact guard still apply. Wait for the sweep to finish at zero.
5. Start **4-point levelling**. The tester discovers onset and upper
   range, returns to parked and automatically approaches about 20 mm.
   For each settled point use **Fill simulated manual heights**, optionally
   edit the example values, click **Record manual measurements**, and then
   **Continue to next height** for the first three points. The generated
   manual top heights include configured plate and parked contact offsets.
6. After the fourth point, click **Return to parked position**, wait for zero
   pressure and idle. **Start levelled distance sweep** now becomes available
   when at least two anchors qualified. Run the automatic up/down sweep.
   It returns to zero at completion. Confirm the parked position, then
   **Disarm / Stop TX**. Open **Review & Save** and export both CSVs.

All new CSVs include `measurement_source` (`simulated` or `physical`),
`output_mode` (`twin_offline`, `twin_easyip`, `live`, or
`measurement_only`), and `test_endpoint`. Do not use simulated data for
physical calibration. Simulated reference rows cannot be imported in physical
measurement mode and vice versa. Existing physical CSVs without these columns
remain readable.

Twin settings and recovery logs are independent of live settings:
`~/.platform_measurement_tester_twin.json` and its corresponding `_recovery`
folder. If `--config example.json` is also passed in twin mode, the filename
used is `example_twin.json`. Save settings if you want to retain the rehearsal
parameters. Saved twin settings are rejected when loaded in physical mode.
As before, launching without a mode flag performs measurement
only; `--live` still requires real connected, fresh, stable sensors and
an explicitly armed live session. `--twin` and `--live` cannot be combined.

## Connecting the devices

### Encoder

Plug the Teensy USB cable into the PC; choose Serial and the corresponding COM
port. Defaults: 57600 baud, channel 0, inversion unchecked. If the Ethernet option
is preferred, choose TCP, default 192.168.1.126:10016 (from supplied firmware).
Click **Connect encoder**. No platform connection is needed.

The original firmware emits `>,e0,e1,e2,e3,e4,e5,millis,\n`, in mm, using
200 counts/mm. Information lines prefixed with # are ignored. Input supports
fragmented and multiple messages, signed timestamps and wraparound. The app
displays the selected channel. Check **Invert encoder direction** when upward
movement causes raw counts to decrease. Corrected position = sign × raw;
lift = sign × (raw − parked zero). The raw reading and zero stored in CSV
remain in the original sensor direction; encoder_sign is +1 or -1.
Changing direction clears the encoder datum and plot history. **Request P2 / I50** is optional: it sends
`P2\nI50\n` to request two decimal places and 50 ms reporting intervals.
These settings affect the encoder module globally, including other clients.
No reset commands are sent. Do not reset counters from another client.

### JY901-BT

Use the module's TTL interface and a suitable USB-to-TTL UART adaptor. Verify
the exact board/version pin labels, supply voltage and logic levels before
wiring. Connect sensor TX to adaptor RX and common GND; the app only reads
the IMU, so the adaptor TX can remain unconnected. Supply power using the
module's documented power connection. Do not use a true bipolar RS-232 port.
Select the other COM port; default baud is 115200, configurable. Click
**Connect IMU**. The normal WIT 11-byte binary angle packet (0x55, 0x53)
is required. Acceleration (0x51) and gyro (0x52) are decoded when supplied.
Other checksum-valid WIT packets are ignored. The tester does not configure
or calibrate the module internally. If necessary use the vendor software to
enable angle output and calibrate the accelerometer on a suitable level
surface, before connecting the tester.

Use the module's standard serial protocol rather than BLE. Documentation:
- WIT standard protocol: https://wit-motion.gitbook.io/witmotion-sdk/wit-standard-protocol/wit-standard-communication-protocol
- Older JY901 Bluetooth family manual: https://images-na.ssl-images-amazon.com/images/I/A1lu-%2BA45mL.pdf
  (check your exact module for any differences).

## Bench procedure — no platform

1. Connect each device independently. Confirm raw readings and message rates
   update; unplug and reconnect to verify stale/disconnected indication.
2. Move the encoder over independently known distances (e.g. 20, 50, 100 mm).
   Check sign and scale; tick Invert encoder direction if necessary. Record the measured and
   expected displacement. Nominal encoder resolution is 0.005 mm, or
   0.01 mm after P2; this is not a guarantee of accuracy.
3. Rigidly mount the IMU on a small fixture/board. Test pitch and roll sign
   on known tilt directions and compare with height differences established
   by spacers/gauge blocks and measured horizontal/point separation.
4. Hold the fixture stationary for 10–15 minutes. Start recording
   to assess noise and drift. Do not change the zero during that log.
5. Use averaged captures for static readings. If one sensor is absent,
   choose Bench / reading; it can save readings for either sensor.
6. Test independent height validation using the procedure below on a
   stable supported fixture if feasible, before testing the platform.

## Geometry and datum

Use platform coordinates +X forward, +Y left, +Z up. Positive roll raises the
left side; positive pitch lowers the nose. The IMU must be mounted rigidly on
the moving frame, not on the floor stand. Keep the orientation fixed.
`Platform axes from sensor` lists the sensor axes corresponding to platform
X,Y,Z, e.g. X,Y,Z for aligned mounting or Y,-X,Z for a 90-degree rotation.
A right-handed signed permutation is required. Apply the mapping and verify
the signs physically. Yaw displayed is raw IMU yaw; it is not used to
calculate vertical differences.

Enter actual coordinates for FL, FR and RC, in mm, for the effective points
tracked by the encoder follower. Z can remain 0 for coplanar targets. All
coordinates must be measured relative to a common origin; do not use
the example below as real platform dimensions:

| Point | X | Y | Z |
|---|---:|---:|---:|
| FL | 500 | 500 | 0 |
| FR | 500 | -500 | 0 |
| RC | -500 | 0 | 0 |

Click **Apply geometry**. Estimates are unavailable until three noncollinear
points are configured. Changing the reference, channel or encoder sign clears
the encoder datum. Changing IMU mapping clears its datum. Disconnecting a
device clears its respective datum; a detected backward Teensy timestamp
jump also invalidates encoder zero (ordinary 32-bit wrap does not).
An external 'r' reset may not be detectable, so do not use it.

With the platform at the parked position, select the correct encoder
position and wait until stationary. **Zero both at parked datum** averages
both sensors. **Zero encoder** and **Zero inclination** allow independent
zeroing. Preserve the same IMU datum when moving the instrument, provided
its mounting and reference have not changed. Re-establish the encoder datum
at each location. The app measures lift relative to the parked position,
not absolute clearance if any underside feature already has a gap.

The calculation uses the world vertical vector expressed in the platform's
body coordinates. Given mapped vertical vectors g (current) and g0 (parked),
known body coordinates p and encoder reference r:

    height(p) = encoder_lift + dot(g - g0, p - r)

This applies tilt changes without small-angle approximations and supports
a nonlevel initial datum. It assumes rigid platform geometry and a follower
that tracks the specified point; horizontal movement/sliding of the contact,
frame flex, mounting tilt and unknown measurement offsets are error sources.
The displayed minimum is the minimum at the three sampled points, not a CAD
hull minimum or a certified dynamic clearance measurement.

## Platform verification (measurement only)

In the default measurement-only mode the utility cannot move the platform.
Use an independently approved test procedure and external control if needed. Fit/relocate equipment only with
the platform appropriately isolated and supported. Avoid travel limits and
pinch zones. The user confirms the contact finger disengages at its encoder endpoint.
The encoder plateau therefore indicates possible loss of contact, not a
mechanical stop of the platform. Independently verify platform motion limits.

Use a test ID that uniquely identifies the load, pose, height and approach,
e.g. `100kg-H050-level-up-01`. Record both ascending and descending
approaches if appropriate. Suggested points: parked, 15, 30, 50, 100,
150 mm, and near verified usable travel. Add modest known roll/pitch
conditions (within the established test procedure) so the check is not
limited to level data.

1. At FL, set the parked datum and confirm axis mapping and coordinates.
2. At each stationary test pose, choose **Reference**, enter its unique
   case ID and press **Snapshot (averaged)** on Capture. Export snapshots later from
   Review & Save. Each reference contains the measured height at FL and predicted
   heights for FR/RC.
3. With the platform at the parked position and isolated, reposition the encoder to FR,
   select FR, then zero encoder at the parked datum. Keep the IMU datum.
4. Reproduce the same physical pose and load/history. Choose **Independent
   check**, enter the same case ID, capture and confirm the prompt. The
   application compares *the prior FR prediction* with the newly measured
   FR height. Repeat the procedure at RC. Do not compare estimates generated
   using the same measured point; those would match by definition.
5. Repeat a few cases with another location as reference. If testing over
   multiple sessions, **Load reference CSV** imports only reference rows.
   IDs must be unique; geometry and axis mapping must match.
6. Aim for absolute error <=1 mm, and accept up to 2 mm for preliminary
   calibration work. Investigate >2 mm. The table shows signed measured minus
   predicted error. A check rejects clearly different inclination/datum
   (>0.10 degrees), but this does **not** establish identical heave. If the
   platform cannot reproduce the same physical pose reliably, use an
   independently verified rigid fixture/height reference or additional
   encoders. Sequential comparisons contain platform repeatability error.

These independent measurement checks remain available in v6. Live pressure
levelling and sweeps are described below; DtoP curve editing and dynamic
validation are not part of this release.

## UI and capture workflow

### Setup

Connect encoder and IMU independently, select the encoder channel,
set inversion, configure the axis mapping and actual measurement
coordinates, then Save settings. Select FL, FR or RC before zeroing.
Raw encoder and raw/mapped IMU readings are shown for diagnostics.
The connection indicators remain visible on every tab. They report
freshness, frame rate and decoder errors; hover over long status messages.

### Capture

Confirm the platform is at the parked position before setting the software datum (no
physical clearance measurement required). Wait for a stationary window,
then zero the encoder and, if required, inclination. Before zeroing,
the encoder readout and plot show direction-corrected raw position;
the inclinometer shows mapped angles. After zeroing they show lift
and relative roll/pitch. The numeric displays are signed and fixed-width.
Point lifts identify the measured point versus estimated points;
the minimum is only the minimum of the three points.

Two time-aligned, scrolling plots show height and inclination. In live mode
a third plot shows pressure words last sent on channels 0–5. Choose
10, 30, 60 or 120 seconds. Default is 30 seconds. Height scale can be
automatic or fixed at 0–200, -5–30 or -1–1 mm; inclination scale can be
automatic or fixed at ±0.1, ±0.5, ±2 or ±10 degrees. Choose Show point
estimates to overlay the two other point lifts when valid. Both plots
use the same relative time axis (0 s = newest displayed sample).
Freeze plots pauses only the plot updates: live values and recording
continue. Unfreezing resumes live plotting, leaving a gap for time spent
frozen. A datum, direction, axis mapping, reference point, geometry or
connection change clears the plot history; it does not rewrite CSV data.
The plots are native Qt widgets, requiring no extra libraries.

- **Start recording** begins a new session without prompting for a
  filename; at least one sensor must provide fresh data. The button
  changes to **Stop recording**. The indicator displays elapsed time,
  number of stream rows and snapshots. Device/config/datum changes
  are locked while recording. In measurement-only mode an actual disconnect
  or timestamp reset stops recording. In armed live mode it invalidates the
  relevant datum and suspends motion, retaining the pressure record until
  disarm; follow the independent hardware procedure, reconnect/re-zero and
  arm a new session. Stale data without a
  disconnect creates a gap; no stale value is plotted as fresh.
- **Snapshot (averaged)** adds one static row to the current session,
  whether or not continuous recording is running. Use Bench / reading
  for single-sensor tests, Reference for a new case, or Independent check
  for a matching case at another location. Case/role can change during
  recording without changing measurement configuration. Snapshots are
  separate from the continuous stream, not a substitute for it.
- **Average window** defaults to 2 seconds. A full recent window is
  required (at least three observations, no long gaps). Reference/check
  requires both sensors fresh, host receive times within 0.25 s, geometry
  and datums set, <=0.2 mm encoder peak-to-peak variation and <=0.05 deg
  inclination peak-to-peak variation. These are provisional stability
  criteria, not absolute accuracy guarantees. Bench snapshots permit
  one sensor, even before setting a datum.
- Acquisition remains as in v1: 25 ms UI polling of latest available
  data; this is not a lossless packet recorder. Plot rendering updates
  about 13 times/s at most, independently of CSV recording. Pairing uses
  host receipt time, not hardware-clock synchronisation. Freshness limit
  is 0.75 s. Missing measurements remain blank, not zero. This tool is
  suited to static testing rather than precision dynamic phase analysis.

### Review & Save

Select the desired session in the dropdown, review row
and snapshot counts, approximate duration between first and last stream
sample, and the snapshot table (including predicted height and signed
validation error). The table uses lift/relative angles when zeroed, and
corrected position/mapped angles otherwise. Use **Save full capture CSV**
for all stream rows, **Save snapshots CSV** for static measurements and
validation checks, or **Save pressure steps CSV** for pressure-test events.
Each file can be exported separately after stopping recording or while
armed in a nonmoving state. The recording stays active and unchanged
when an armed export is made. Use **Load reference CSV** to import prior reference rows
while disarmed and not recording;
v1 files remain compatible. Existing in-memory references are retained
when creating a new session.

If you only take snapshots, the first snapshot automatically starts a
session. **New snapshot session** marks the next snapshot as the start of
a separate session. Starting a continuous recording always begins a new
session; earlier sessions remain selectable.

Recovery files are created as data is captured and flushed incrementally.
The default folder is `~/.platform_measurement_tester_recovery/`; with
`--config measurement_config.json` it is `measurement_config_recovery/`
beside that config. Each session has a dated unique subdirectory containing
`full.csv` (if recorded), `snapshots.csv` and/or `pressure_steps.csv`. The files remain after
closing the app or exporting. Reopening with the same config discovers
previous sessions so you can export them later. Reference IDs are not
automatically imported from previous sessions; use Load reference CSV.
Export is a copy, not a move. The app never automatically deletes
recovery data; periodically back up and remove unneeded sessions manually
with the app closed. Flushing reduces loss on app failure, but is not a
guarantee against OS, storage or power failure.

The original v1/v2 columns are retained. v3 appends the pressure-test columns
(older reference CSVs remain importable). The original fields include: UTC timestamp, type
(reading/reference/check/stream), case ID, encoder channel/sign,
raw/zero/lift, Teensy milliseconds, host receipt times/skew, raw and
mapped angles, zero angles, axis mapping, geometry, three heights, sampled
minimum, averaging window/spans, optional acceleration/gyro, and independent
check prediction/error/assessment. Raw IMU angles and acceleration/gyro are
the latest available measurements, not averaged values. Host monotonic
seconds are local to the current process. A live estimate is not a
validation pass.

## Live pressure control

**Important:** direct pressure commands do not invoke the POC workspace,
muscle contraction limits, posture control, or dynamic safety facilities.
Use a verified ground-loading commissioning setup with secured ballast,
a clear exclusion area, independent physical emergency stop, and the
platform's approved pressure/motion envelope. Test no-rider first.
Do not run POC, Pose Sender or another valve sender concurrently.
Use the independent isolation/support procedure for fitting/repositioning
the instrument. Do not enter the moving-platform area to measure height.
Software Hold/Disarm is not an E-stop and does not vent the valves.

### Setup

1. Launch with `--live`. Connect both devices in Setup. Select FL,
   tick **Invert encoder direction** and check that upward travel produces
   increasing readings. Set the encoder software zero with platform
   at the parked position. Hardware counters are not reset by the app.
2. Establish a verified level reference for the IMU. Zero inclination at
   a known level surface or set the relative roll/pitch target in Test
   parameters to values measured with a physically level platform.
   Do not assume the parked inclination is necessarily the true level reference.
   Both datums, fresh synchronized data and a stable encoder zero
   (within 1 mm) are required to arm. Geometry coordinates are optional
   for levelling; supply them to calculate the other point estimates.
3. Switch to Pressure Control. Set target IP and **actual payload (kg)**.
   Check all settings in **Test parameters…**. Defaults are a starting
   proposal, not verified limits: ceiling 6000 mbar per valve, pressure step
   100 mbar, five cycles, controlled slew 300 mbar/s, discovery slew
   100 mbar/s, 5 s minimum dwell, 45 s settling timeout. Set the commissioning ceiling/bounds appropriate
   to your actual platform. The minimum dwell must be at least the averaging
   window. Stability remains the v2 criteria (0.2 mm / 0.05° over the
   configured window). The tilt bound (default 5° relative to level target)
   suspends the test; it does not certify a safe platform attitude.
4. **Arm** requires explicit confirmation; it opens the EasyIP socket and
   starts a recovery recording, but sends no pressure write until Apply
   manual or a test is started. Advisory pressure polling reads six actual
   words at registers 10–15. As with Pose Sender, missing readback does not
   block arming, sending or measurement. Commands write six words 0–5,
   without a piston word, using the current POC PressureMonitor/EasyIP
   implementation. No POC configuration or pressure curve is written.

### Manual pressure

Enter six valve pressures and press **Apply manual**. The tester slews to
the vector, waits for a stationary measurement and records it. Values above
the approved ceiling are rejected, not silently clipped. Manual pressure
commands can be entered after Hold/abort test. A suspected out-of-range
encoder stops further increasing commands.

**Hold / abort test** cancels the sequence and retains the last sent vector;
it does not prevent pneumatic movement. **Return to parked position** slews to six
zero words, remains armed, and reports zero commanded (not confirmed
zero physical pressure or the physical parked position). Verify the parked position before restarting.
**Disarm / Stop TX** closes the socket and recording. Disarming at nonzero
or uncertain state requires confirmation of independent physical safety
and latches re-arm until restart. No UDP stop is proof of depressurisation.
Sensor data loss, negative height below -0.5 mm (or larger configured
plateau noise margin), excessive tilt, or unsettled timeout suspends the
sequence; command is held. A write-output exception stops TX and latches
the fault. Use the independent hardware procedure if necessary.

### Four-point levelling test

The encoder is nearest valve 5 (FL), reset by the parked software datum and
inverted. There is no pose/kinematic controller in this test.

1. From confirmed parked zero, press **Start 4-point levelling** and
   confirm the full discovery/return/first-height operation. Ramp equal
   pressures and record first lift onset, settled low-range and intermediate
   checkpoints. Use the configured fast travel slew between checkpoints
   and the slower discovery slew near the upper range.
2. Confirm a settled plateau (default change within 0.2 mm) at distinct
   pressures, or record the configured pressure ceiling. A plateau may
   be loss of encoder contact or equilibrium; an unexpectedly early
   plateau or pressure ceiling is not evidence of a verified endpoint.
3. Reserve the contact margin and further approach margin below the
   smaller of the observed endpoint and expected end. Divide the interval
   from configured low target to this upper target into thirds. Return to
   zero and require fresh stationary parked readings before starting
   the first level. No extra intermediate operator confirmation is required.
4. Approach levels 1–3 using settled discovery lookup and previously
   measured differential pressures; use fast bulk motion and slower
   final approach. Refine common pressure if necessary (suspend if still
   more than 5 mm from target).
   For level 4, use the v9 initial seek and downward-only recovery
   described above, accepting a distinctly higher but possibly lower
   than nominal valid settled reading. Actual settled lift is recorded. For all four points, freeze the FL
   pressure during inclination levelling and
   probe two bounded coordinated patterns of the other five pressures,
   one roll-like and one pitch-like. The patterns use the verified
   ground-loading CAD channel order. They identify the measured local
   two-by-two inclination response; the solution is iterated only after
   settling. The default probe amplitude is 50 mbar, maximum correction
   per step 100 mbar, and maximum offset from initial per-channel
   pressure 500 mbar. Actual command vectors, not nominal ratios, are
   saved. No assumed sign or fixed sensitivity is used to solve the trim.
   Check the empirical response and other platform motions in the first
   no-load trial. These are bounded commissioning probes, not active
   dynamic levelling or six-DOF position control.
5. Preferred: both angle errors within 0.1° of the level reference.
   If not achieved after 90 s, accept 0.2° and allow another 60 s.
   These times are adjustable. A singular/weak response or pressure bound
   also triggers the relaxed result if possible. Otherwise record
   unsuccessful; do not chase unobservable or excessive corrections.
   Each probe/trim is independently subject to the settling timeout.
   If data go stale or the FL height enters the contact margin while
   levelling, hold and inspect instead of treating the height as valid.
6. At each level, the tester holds pressure and waits for manual height
   measurements. Enter floor-to-TOP-of-checker-plate readings in mm at
   FR and rear centre (RC); independent FL is optional, recommended.
   For the assumed 6 mm vertical offset:
      - apparent contact height = manual top height − 6 mm
      - lift relative to parked datum = contact height − parked contact gap
   The common parked contact gap defaults to 0, matching the requested
   assumption that contact point is at floor datum at the parked position. If it is
   actually above the floor, measure and enter the correction. If gaps
   at different points differ, account for each separately in analysis;
   there is only one common gap setting in this release. Both raw top
   reading and corrected values are saved; FL/FR/RC differences are
   calculated relative to manual FL if entered, otherwise encoder FL.
   So a top reading of 86 mm is 80 mm to the contact point (or 80 mm
   lift at zero parked gap). Do not substitute a relative IMU estimate
   for an independent manual measurement.
7. Press **Record manual measurements** (or explicitly Skip) to record
   the point without initiating movement. Recheck readings if the platform
   has changed since the settled result; the app will require a second
   record click. After levels 1–3, press **Continue to next height**. Confirm
   the area and measuring equipment are clear at each prompt. The fourth
   result leaves the platform held. Return to parked position, verify
   parked position, and either stay armed for the distance sweep or save
   the CSV for later use via **Load calibration CSV…**. Repeat for each payload.

The ramp, observed onset, settled scout checks, endpoint, verified parked
return and level probes are logged separately. Ramp rows (`kind=scout_ramp`) are explicitly
provisional and marked unstable; use them only as initial height lookup
seeds. They include the measured attitude and last transmitted vector. Use the four rows
`kind=level` in `pressure_steps.csv` for pressure balancing analysis.
Use only qualified, in-range, stationary results for interpolation; the
actual final FL height may differ from the requested level because the
other muscles influence heave. Do not extrapolate to 15 mm from a
20 mm lowest test. Obtain lower-height data separately.

### Pressure sweep

Enter ratios for all valves relative to FL (ratio 1 fixed for valve 5).
Default all ratios 1 produces equal pressures. This is fixed feedforward
balance only; level-test rows are intended for subsequent analysis, not
automatically loaded into the conventional pressure sweep; use the new levelled distance sweep for feedback calibration.

**Start pressure sweep** runs the requested cycles in ascending
nominal increments followed by descending measurements at the same
nominal setpoints. The highest possible nominal pressure is limited so
no channel exceeds the ceiling. Ascending increments stop when FL lift
enters the anticipated endpoint minus contact margin, or when the pressure
ceiling is reached. If the contact margin is encountered during a ramp,
the current sent vector is held before reversal. Contact-range readings
are explicitly flagged; they are not verified heights. An unsettled
point is logged and the sequence suspended rather than silently accepted.
Return to parked position and verify the parked position after completion; zero is commanded,
not proof of the physical parked position. Sweep mode uses configured anticipated
endpoint; update it from the scout result after disarming.

### Outputs

- `full.csv`: original live sensor columns plus test mode, payload,
  level/cycle/pressure direction, nominal pressure, sent and requested
  six-channel pressures, advisory actual words (blank when absent),
  sensor contact status and measurement limits. The row captures last
  sent pressure at sampling time; timing is host-observed, not a
  valve readback guarantee.
- `pressure_steps.csv`: separate recoverable event rows, including
  provisional scout_ramp, scout_onset, scout_peak, scout_recontact, scout_end,
  scout_parked, approach (older captures also contain settled scout/scout_min),
  highest_backoff, highest_approach, trim, preliminary level result, final
  `level`, pressure_step, manual, fault and return. Each level includes
  initial/final command vector, initial and final readings, requested
  height, measured height, manual top/contact/lift readings, differences,
  elapsed settling/levelling time and preferred/acceptable/unsuccessful.
- `snapshots.csv`: existing independent checks and averaged snapshots.

Review & Save lists earlier sessions and exports files separately.
Automatic session recovery always retains the original CSV. Keep test load,
ballast placement and IMU orientation consistent when comparing tests.
In future use the measured pressure vectors versus FL pressure or actual
height to create per-load interpolated balance curves.

## Verification and files

From extraction root:

```powershell
py -3.11 -m unittest discover -s tools/platform_measurement_tester/tests -v
```

Tests exercise both protocol decoders (fragmentation, resynchronisation,
checksum, negative data), geometry/signs and nonlevel datum, sample freshness,
validation thresholds, a mocked serial transport, TCP loopback and a synthetic Qt UI capture/check
workflow. The Qt test skips if PyQt5 is unavailable.

### Changes relative to v8 (all paths inside ZIP)

Under `tools/platform_measurement_tester/`:

Changed:
- `pressure.py` — highest-point seek, bounded downward-only recontact,
  restart trim from reduced FL pressure and record actual upper anchor.
- `__init__.py` — version 9.0.0.
- `README.md` — updated highest-point procedure and limits.
- `tests/test_pressure.py` — 193/206 overshoot, initial undershoot,
  trim recontact, bounded stuck plateau, and fault/duplicate-anchor checks.

New: none. Deleted: none.

All other files are unchanged. The full ZIP may replace the tester folder
without changing POC production code. No additional packages required.

51 automated tests passed offscreen with PyQt5, including the complete
new four-point and distance-sweep workflow and a synthetic delayed-response test. Existing serial/TCP decoders,
calculation and reference-check tests remain. Pure sequence tests model
a saturating follower and coupled inclination response; the mock GUI
test confirms output despite missing pressure readback, no command on
Arm, a stale sensor stopping increments, and recovery CSV export.
The POC EasyIP and PressureMonitor source was checked at revision
0ed05c668edce0dbdd100b9d25f00fe7ceb09af2; a separate loopback check
using that exact protocol source verified the six-word write and
advisory read/response/freshness behavior (ephemeral test port).

Actual platform pressure response, valve trim gains, IMU level accuracy,
contact range, and commissioning limits have NOT been validated in this
environment. User-confirmed v2 serial interface operation is retained.
No production DtoP files or POC settings are changed.
