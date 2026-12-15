# Platform Measurement Tester v2.0.0

## Purpose and scope

Evaluate one 200 mm linear encoder (via the existing MultiEncoderTeensy firmware)
and a JY901-BT IMU used as an inclinometer, before developing pressure/height
capture or automatic levelling. The application **cannot command the platform**:
there are no Festo, EasyIP, DtoP, POC runtime, arm, park, or movement controls.
It can operate with either sensor alone, or both simultaneously.

### Installation (Windows)

Extract `Platform_Measurement_Tester_v2.zip` into the existing POC repository
root, replacing the v1 files under `tools/platform_measurement_tester/`. This is
a full standalone package, not a patch. Alternatively extract into an empty
working directory; no POC checkout is necessary. The v1 settings file remains
compatible and dependencies are unchanged. From the extraction root:

```powershell
py -3.11 -m pip install -r tools/platform_measurement_tester/requirements.txt
py -3.11 -m tools.platform_measurement_tester
```

Use another Python 3.10+ interpreter if preferred, consistently for installation
and launch. On Linux use `python3` instead of `py -3.11`; grant your account
normal serial-device access if needed.

Settings are stored only when **Save settings** is pressed, in
`~/.platform_measurement_tester.json`. Use an independent settings file with:

```powershell
py -3.11 -m tools.platform_measurement_tester --config measurement_config.json
```

No production configuration, firmware or existing tester is changed. Software
datums are deliberately not persisted across app restarts.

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
lift = sign × (raw − seated zero). The raw reading and zero stored in CSV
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

With the platform physically seated on the floor, select the correct encoder
position and wait until stationary. **Zero both at seated datum** averages
both sensors. **Zero encoder** and **Zero inclination** allow independent
zeroing. Preserve the same IMU datum when moving the instrument, provided
its mounting and reference have not changed. Re-establish the encoder datum
at each location. The app measures lift relative to the seated position,
not absolute clearance if any underside feature already has a gap.

The calculation uses the world vertical vector expressed in the platform's
body coordinates. Given mapped vertical vectors g (current) and g0 (seated),
known body coordinates p and encoder reference r:

    height(p) = encoder_lift + dot(g - g0, p - r)

This applies tilt changes without small-angle approximations and supports
a nonlevel initial datum. It assumes rigid platform geometry and a follower
that tracks the specified point; horizontal movement/sliding of the contact,
frame flex, mounting tilt and unknown measurement offsets are error sources.
The displayed minimum is the minimum at the three sampled points, not a CAD
hull minimum or a certified dynamic clearance measurement.

## Platform verification (measurement only)

This utility cannot move the platform. Use an independently approved test
procedure and external control if needed. Fit/relocate equipment only with
the platform appropriately isolated and supported. Avoid travel limits and
pinch zones. A 200 mm nominal encoder range is not a verified safe stroke;
check the mounting and remaining mechanical travel independently.

Use a test ID that uniquely identifies the load, pose, height and approach,
e.g. `100kg-H050-level-up-01`. Record both ascending and descending
approaches if appropriate. Suggested points: seated, 15, 30, 50, 100,
150 mm, and near verified usable travel. Add modest known roll/pitch
conditions (within the established test procedure) so the check is not
limited to level data.

1. At FL, set the seated datum and confirm axis mapping and coordinates.
2. At each stationary test pose, choose **Reference**, enter its unique
   case ID and press **Snapshot (averaged)** on Capture. Export snapshots later from
   Review & Save. Each reference contains the measured height at FL and predicted
   heights for FR/RC.
3. With the platform safely seated/isolated, reposition the encoder to FR,
   select FR, then zero encoder at the seated datum. Keep the IMU datum.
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

The first pass deliberately does not attempt sensor/pose control, automatic
test-height moves, auto-levelling, DtoP curve editing or dynamic validation.

## UI and capture workflow

### Setup

Connect encoder and IMU independently, select the encoder channel,
set inversion, configure the axis mapping and actual measurement
coordinates, then Save settings. Select FL, FR or RC before zeroing.
Raw encoder and raw/mapped IMU readings are shown for diagnostics.
The connection indicators remain visible on every tab. They report
freshness, frame rate and decoder errors; hover over long status messages.

### Capture

Confirm the platform is seated before setting the software datum (no
physical clearance measurement required). Wait for a stationary window,
then zero the encoder and, if required, inclination. Before zeroing,
the encoder readout and plot show direction-corrected raw position;
the inclinometer shows mapped angles. After zeroing they show lift
and relative roll/pitch. The numeric displays are signed and fixed-width.
Point lifts identify the measured point versus estimated points;
the minimum is only the minimum of the three points.

Two time-aligned, scrolling plots show height and inclination. Choose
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
  are locked while recording. Actual device disconnect or a detected
  encoder timestamp reset stops recording and invalidates the relevant
  datum; reconnect/re-zero and start a new session. Stale data without a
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

Stop recording, select the desired session in the dropdown, review row
and snapshot counts, approximate duration between first and last stream
sample, and the snapshot table (including predicted height and signed
validation error). The table uses lift/relative angles when zeroed, and
corrected position/mapped angles otherwise. Use **Save full capture CSV**
for all stream rows or **Save snapshots CSV** for static measurements and
validation checks. Either file can be exported separately and named at
this stage. Use **Load reference CSV** to import prior reference rows;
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
`full.csv` (if recorded) and/or `snapshots.csv`. The files remain after
closing the app or exporting. Reopening with the same config discovers
previous sessions so you can export them later. Reference IDs are not
automatically imported from previous sessions; use Load reference CSV.
Export is a copy, not a move. The app never automatically deletes
recovery data; periodically back up and remove unneeded sessions manually
with the app closed. Flushing reduces loss on app failure, but is not a
guarantee against OS, storage or power failure.

The CSV schema is unchanged from v1: UTC timestamp, type
(reading/reference/check/stream), case ID, encoder channel/sign,
raw/zero/lift, Teensy milliseconds, host receipt times/skew, raw and
mapped angles, zero angles, axis mapping, geometry, three heights, sampled
minimum, averaging window/spans, optional acceleration/gyro, and independent
check prediction/error/assessment. Raw IMU angles and acceleration/gyro are
the latest available measurements, not averaged values. Host monotonic
seconds are local to the current process. A live estimate is not a
validation pass.

### Suggested first v2 checks

1. Connect both serial devices using the already verified settings.
2. Tick inversion; move the follower upward by a known distance and
   confirm corrected position increases. Zero and check positive lift.
3. Hold stationary, select 30 s and a narrow inclination scale; observe
   noise and drift. Confirm values don't shift or resize at digit boundaries.
4. Start recording, freeze plots, move the measurement fixture by a known
   amount, and unfreeze. Check recording continued and live values updated.
5. Take averaged snapshots, stop, review and export both files.
   Restart to verify session recovery and persistent inversion (Save settings).
6. Continue the existing three-point validation procedure, targeting
   1 mm error and a provisional limit of 2 mm.

## Verification and files

From extraction root:

```powershell
py -3.11 -m unittest discover -s tools/platform_measurement_tester/tests -v
```

Tests exercise both protocol decoders (fragmentation, resynchronisation,
checksum, negative data), geometry/signs and nonlevel datum, sample freshness,
validation thresholds, a mocked serial transport, TCP loopback and a synthetic Qt UI capture/check
workflow. The Qt test skips if PyQt5 is unavailable.

### Changes relative to v1 (paths inside ZIP)

Changed:
- `tools/platform_measurement_tester/app.py` — three-tab layout, inversion,
  fixed-width readouts, plot integration, recording and review.
- `tools/platform_measurement_tester/__init__.py` — version 2.0.0.
- `tools/platform_measurement_tester/README.md` — updated workflow.
- `tools/platform_measurement_tester/tests/test_gui.py` — updated and
  expanded synthetic GUI coverage.

New:
- `tools/platform_measurement_tester/plots.py` — Qt scrolling plots.
- `tools/platform_measurement_tester/recording.py` — recovery sessions and
  CSV export.

Unchanged: `__main__.py`, `acquisition.py`, `protocols.py`,
`measurement.py`, `requirements.txt`, `tests/test_acquisition.py`,
`tests/test_measurement.py`.

The package passed 22 automated tests including Qt offscreen, synthetic
inversion, fixed-width values, freeze while recording, export/recovery,
old sign setting migration and the existing reference/check workflow.
v1 physical serial operation was confirmed by the user; v2 has not been
tested with the actual Teensy and JY901-BT in this environment. No new
pressure, Festo or platform control functionality is included.
