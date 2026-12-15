# Platform Measurement Tester v5.0.0

## Purpose and scope

Evaluate one linear encoder (existing MultiEncoderTeensy firmware) and
JY901-BT inclinometer; optionally command the six Ground-Loading Platform
valves for static manual, pressure-sweep, four-height levelling and calibrated distance-sweep tests.
Measurement-only mode remains the default and works with either/both sensors.
Live mode is an engineering commissioning tool, not the POC motion or
safety controller. It deliberately bypasses pose, DtoP, park/unpark and
workspace/actuator-length calculations. It is not for occupied operation.

## v5: full-range levelled distance sweep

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
   Stay armed with the same payload, instrument geometry and datums.
   Wait for idle and confirm the parked position.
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

- A completed four-point test must yield at least two qualified (preferred
  or acceptable) anchor results in the **same armed session**. Seeds are
  interpolated piecewise between measured heights. For 10/15 mm below the
  first nominal 20 mm anchor, the ascending scout supplies the common
  pressure and differential corrections are tapered toward parked zero.
  This is an initial seed, not a verified calibration extrapolation. If
  the highest anchor failed, the sweep ends at the highest qualified one,
  not the unverified range. Calibration is not carried across disarm,
  payload changes, a new four-point test, or a distance-test fault.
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
- No point above the qualified range is commanded from this calibration.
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

Extract `Platform_Measurement_Tester_v5.zip` into the existing POC repository
root, replacing the v4 files under `tools/platform_measurement_tester/`.
This is a full package, not a delta. For measurement-only use, it can also be
extracted into an empty directory. Live operation requires an existing
complete POC checkout with prior updates applied, including Pose Sender's
`output/fstlib/pose_sender_logic.py` and `easyip.py`. Existing tester settings
are compatible and no additional Python dependencies are required beyond POC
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
   6000 mbar/s command slew so a rehearsal finishes quickly. These are twin
   settings, not recommendations for live operation. The ordinary limits
   and contact guard still apply. Wait for the sweep to finish at zero.
5. Start **4-point levelling**. Wait for the endpoint scout and return to
   the parked position, then click **Confirm parked position / continue**. For each
   settled point use **Fill simulated manual heights**, optionally edit the
   example values, click **Record manual measurements**, and then continue.
   The generated manual top heights include the configured plate and parked
   contact offsets, plus geometry-derived estimates if geometry is entered.
   Without geometry, the three heights are identical examples.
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

These independent measurement checks remain available in v5. Live pressure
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

Stop recording, select the desired session in the dropdown, review row
and snapshot counts, approximate duration between first and last stream
sample, and the snapshot table (including predicted height and signed
validation error). The table uses lift/relative angles when zeroed, and
corrected position/mapped angles otherwise. Use **Save full capture CSV**
for all stream rows, **Save snapshots CSV** for static measurements and
validation checks, or **Save pressure steps CSV** for pressure-test events.
Each file can be exported separately after disarming/stopping recording. Use **Load reference CSV** to import prior reference rows;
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
   100 mbar, five cycles, controlled slew 300 mbar/s, 5 s minimum dwell,
   45 s settling timeout. Set the commissioning ceiling/bounds appropriate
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

1. From confirmed parked zero, press **Start 4-point levelling**. A
   preliminary equal-pressure ascending scout steps from zero, waiting for
   stability at every step. A near-end plateau is a new pressure with
   settled height change within the configurable 0.2 mm band, near the
   anticipated endpoint (default 205 mm based on the earlier run, band
   10 mm). The finger loses contact at its mechanical endpoint rather
   than exerting a platform stop. The app stops increasing at the first
   near-end plateau or after two successive flat steps above initial lift
   elsewhere. An early plateau is marked ambiguous; a pressure ceiling
   reached first is also identified, not claimed as a confirmed endpoint.
2. The plateau reading is recorded, but is not a reliable height once the
   finger disengages. The highest levelling target is the highest
   observed scout height below (plateau/ceiling height minus configurable
   contact margin, default 5 mm, plus 0.5 mm additional headroom).
   This may be several mm below the nominal 200 mm upper test height,
   depending on the pressure increment and response. The margin is for
   measurement validity, not protection of the finger. The four nominal
   targets are the low height (default 20 mm), two evenly spaced
   intermediates, and this highest in-range target. If insufficient range
   is measured, stop and inspect rather than extrapolate.
3. The scout commands a controlled return to zero. Wait for the stable
   parked encoder reading and use **Confirm parked position / continue** only
   after confirming the platform is at the parked position. The datum is retained.
4. Approach each target using the measured ascending scout lookup and
   small pressure refinements (suspend if still more than 5 mm from target).
   Target heights are approximate; actual
   settled height is recorded. In levelling, freeze the FL pressure and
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
   record click. For levels 1–3, separately press **Continue to next height**
   and confirm the area and measuring equipment are clear. The fourth
   result leaves the platform held. Return to parked position, verify parked position, then
   disarm. Repeat for each payload.

The scout and level probes are logged separately, including initial and
final pressure vectors and measured attitude. Use the four rows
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
  scout, endpoint, approach, trim, preliminary level result, final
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

### Changes relative to v4 (all paths inside ZIP)

Under `tools/platform_measurement_tester/`:

Changed:
- `app.py` — prefilled geometry, parked-position terminology, live span.
- `pressure.py` — calibration anchors, bounded up/down distance sequence.
- `pressure_ui.py` — distance controls, progress, analysis columns, terminology.
- `measurement.py` — parked-position wording.
- `simulated_sensors.py` — parked-position wording.
- `__init__.py` — version 5.0.0.
- `README.md` — procedures and CSV analysis.
- `tests/test_twin.py` — complete offline workflow including distance sweep.

New:
- `distance.py` — bounded target generation and calibration interpolation.
- `tests/test_distance.py` — interpolation, hysteresis, guard and geometry tests.

All other files are unchanged. The full ZIP may replace the tester folder
without changing POC production code. No additional packages required.

Automated tests run offscreen with PyQt5. Existing serial/TCP decoders,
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
