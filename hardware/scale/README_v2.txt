MDX scale prototype V2.1
========================

Files
  scale_proto_v2.py   MicroPython HX711 measurement and calibration commands
  scale_cal_v2.py     Calibration persistence module (new)
  scale_usb_v2.py     USB/CSV module, loaded on demand (new)
  scale_logger_v2.py  Python 3 PC USB console / CSV logger
  README_v2.txt       This guide (updated)

Install
  1. Extract the ZIP to a directory on the PC.
  2. In Thonny, save ALL THREE MicroPython .py files (scale_proto_v2.py,
     scale_cal_v2.py, scale_usb_v2.py) in the device root directory.
     Replace the previous scale_proto_v2.py. Keep existing scale_cal_0.txt
     and scale_cal_1.txt files if present; they are compatible.
     Disable any old main.py/autostart during initial tests.
  3. DO NOT use F5 to run the complete editor buffer on a SAMD21.
     At the >>> prompt, press Ctrl+D to soft reboot. Then enter:
         import gc
         gc.collect()
         print(gc.mem_free())
         import scale_proto_v2 as s
         gc.collect()
         print(gc.mem_free())
         s.status()
         s.live()
     Stop live readings with Ctrl+C. Use s.tare(), s.calibrate(5.0), etc.
  4. If MemoryError persists, report the command where it occurred and
     both free-heap values (if available). If s.live() works but USB logging
     fails, report that separately. V2.1 reduces peak source compilation
     requirements but has not been tested on physical SAMD21 hardware.
  5. After verifying the manual import, optional main.py:
         import scale_proto_v2 as s
         s.live()
     PC logger can import the firmware directly; main.py is not required.

V2.1 changes
  * Separate calibration storage and USB command server into small modules.
  * USB/CSV code loaded only when requested; collect garbage before imports.
  * V2 wire protocol and calibration files retained; PC logger unchanged.
  * No automatic tare or change to HX711 pin mapping.
  * CPython simulated ADC, calibration storage, stability and logger tests
    passed. Actual heap requirements on your MicroPython build are unmeasured.

The pin mapping and HX711 A/128 reading code are inherited from V1.
XIAO D0 connects to DT (SAMD21 GPIO2, RP2040 GPIO26).
XIAO D1 connects to SCK (SAMD21 GPIO4, RP2040 GPIO27).
No RS485 is required.

Calibration (Thonny)
  Press Ctrl+C to stop live readings.
  With the finished scale empty and settled, enter:
      s.tare()
  Put an accurately known mass centrally on the scale and wait for it to
  settle. For example, for 5 kg:
      s.calibrate(5.0)
  Then:
      s.status()
      s.live()

  The same commands can be issued with the PC logger (see below).
  Calibration is saved immediately after a successful explicit command.
  Taring preserves the previous sensitivity if already calibrated.
  To recalibrate, explicitly tare empty, apply the known mass, calibrate.
  There is no automatic tare, including on startup or after ADC reset.
  Before calibrating for the first time, readings are marked UNCALIBRATED.
  Calibration from V1 was only in RAM, so calibrate once in V2.

  The two device files /scale_cal_0.txt and /scale_cal_1.txt are alternated
  on calibration changes and include generation numbers and checksums.
  Startup selects the latest valid file; if the newest is damaged it
  falls back to the older valid file. STATUS reports the generation.
  If neither is valid the unit reports UNCALIBRATED. Back up both files
  if you want to preserve calibration when reflashing the controller.
  These files are specific to the individual scale. Do not copy them
  between scales. Never tare with the motion platform on the scale
  unless you deliberately intend to redefine zero.

Live readings
  A median of five fresh conversions is reported each time, together with
  their peak-to-peak span in counts and kg (when calibrated).
  STABLE means the observed sample-group extrema over a window of at
  least 2 seconds differ by no more than 0.20 kg. WARMING means the window
  is incomplete; UNSTABLE means its range exceeds that threshold.
  Edit STABLE_KG at the top of the firmware if a different tolerance
  is required. A gap exceeding 1.5 seconds or an ADC error clears the
  stability history. INVALID means weight is unavailable, never a stale
  last value. Noise and stability describe variation, not accuracy.

PC capture
  Install pyserial from a PC terminal:
      python -m pip install pyserial

  Close Thonny or disconnect its serial backend BEFORE opening the logger.
  To identify the port:
      python scale_logger_v2.py --list
  Start the logger, substituting the correct port:
      python scale_logger_v2.py --port COM7

  It interrupts any running live loop, invokes the V2 command server from
  the MicroPython REPL, opens a new timestamped CSV in the current folder,
  and shows the saved calibration. It does not tare or calibrate.

  Interactive commands:
      status
      tare
      cal 5
      read
      capture 30 5 centre
      capture 30 5 FL
      capture 30 5 FR
      capture 30 5 BL
      capture 30 5 BR
      capture 30 0 unloaded
      capture 120 - creep
      quit

  capture arguments are duration in seconds, known reference mass in kg
  (or '-' if unknown), and a descriptive label. Use the actual reference
  mass for your test, not necessarily 5 kg. Captures are appended to the
  same session CSV and receive separate capture IDs. Move the test weight
  between capture commands and allow it to settle when evaluating static
  accuracy. To evaluate loading transients, start a capture before moving
  the weight and label it accordingly. Ctrl+C exits the logger and flushes
  completed rows. A partially received measurement is not recorded.

  Optional:
      python scale_logger_v2.py --port COM7 --output corner_test.csv
  Existing output files are not overwritten. The default request period
  is 0.5 seconds; at HX711 10 SPS the fresh six-conversion acquisition
  limits the actual reporting rate to roughly 1.5-2 rows per second.
  No continuous flash logging is performed on the XIAO.
  For a Thonny-only diagnostic, s.csv_live() prints CSV-formatted lines
  to its console until Ctrl+C. PC logger is recommended for saving data.

CSV fields
  PC local timestamp with UTC offset, capture ID, capture elapsed seconds,
  label, reference kg, signed error kg (measured minus reference),
  sequence, device ticks_ms, raw median, span counts, kg, span kg,
  stability-window span kg, status, zero counts, counts/kg,
  calibration generation, and error text. Device ticks_ms wraps;
  use the PC timestamp or capture elapsed seconds for plotting.
  Uncalibrated and invalid weight fields are blank. Analyze only STABLE
  rows for static accuracy, but keep other rows for diagnosing transients
  and faults. For repeatability, compare independent loading cycles.

USB line protocol (for later RS485 adaptation)
  Enter usb() at the MicroPython prompt.
  Device announces OK,READY,2,<platform>.
  Send ASCII commands ending in newline:
    STATUS        -> OK,STATUS,2,platform,state,zero,factor,ref,gen,threshold
    TARE          -> OK,TARE,zero,noise_counts,gen or ERR,message
    CAL <kg>      -> OK,CAL,factor,ref,gen or ERR,message
    READ          -> DATA,seq,device_ms,raw_counts,span_counts,weight_kg,
                     noise_kg,window_span_kg,status,zero_counts,
                     counts_per_kg,cal_gen,error
                     (all fields are on one line)
    EXIT          -> OK,EXIT and returns to REPL
  Echo and REPL messages can also appear on USB. The PC logger ignores
  unrelated lines. No RS485 framing, node address or CRC is implemented
  yet. Those belong in the subsequent multi-scale release.

Suggested tests
  Zero stability, known deadweights at several masses, centre and corner
  positions, repeated load/unload, creep and return to zero. Repeat at
  intended operating loads only within the mechanically qualified limits.
  This prototype is for measurement/diagnostics, not a safety interlock.

Verification
  CPython simulation tested both pin maps, 25 clock pulses and signed
  conversion, ADC saturation, startup with no tare/writes, successful
  tare/calibration and restart recovery, preservation of calibration on
  rejected calibration, damaged-slot fallback, stability and gap/error
  reset, USB command parsing, fragmented serial response, and CSV
  reference/error columns including invalid samples.
  Real MCU memory availability, HX711 timing, USB REPL attach and flash
  persistence still require a hardware test on the SAMD21/RP2040.
