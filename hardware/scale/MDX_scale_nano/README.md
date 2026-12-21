# MDX Scale Nano v1 — WS300
Arduino Nano (classic ATmega328P), HX711, 128x64 SSD1306 OLED, tare button.
Replaces the old JsonScale sketch; **no wiring changes**.

## Install
1. Keep the old JsonScale ZIP and record your existing scale reference
   measurements. The Arduino replacement does not import historical zero or
   the hardcoded factor (11230.65 counts/kg).
2. Extract the ZIP to a new folder. In Arduino IDE, install "U8g2" by
   olikraus through Library Manager, and ensure Arduino AVR Boards is
   installed. Open MDX_Scale_Nano_v1/MDX_Scale_Nano_v1.ino. Keep its two
   header files beside it. No external HX711 library is needed.
3. Select Arduino Nano, ATmega328P, and the correct port. For a classic
   Nano using the older bootloader use ATmega328P (Old Bootloader) if
   upload fails. Verify first; check IDE flash/SRAM report. Target global
   SRAM <= 1200 bytes, leaving ~800 bytes for the stack. The actual AVR
   build and SRAM figures have NOT been verified here. Do not flash an
   incompatible Nano variant. Upload once verified.
4. Set the Serial Monitor to 115200, line ending Newline or Both NL & CR.
   The board announces OK,READY,2,nano; STATUS must return
   OK,STATUS,2,nano,UNCALIBRATED,... on a fresh EEPROM.
   (A valid previous Nano V2 calibration is retained.)
5. With the scale empty and settled, send TARE. Apply a known reference
   mass (e.g. 50 kg) centrally, let it settle, then send CAL 50. The
   response reports counts/kg and calibration generation. Use a suitably
   verified reference; never exceed the qualified mechanical capacity.
6. Remove the load and verify zero, then test known loads, corner loading,
   repeatability, creep and power-cycle/USB-reconnect with a load
   applied. Never tare a loaded platform unless intentionally redefining
   zero. Verify the display, button and PC readings match.
7. Close Serial Monitor before opening the updated PC logger or tester.

## Hardware
D2 tare button active LOW / INPUT_PULLUP, D3 HX711 DOUT, D4 HX711 SCK,
A4/A5 OLED hardware I2C. Gain A128, 115200 baud, U8g2 single-page mode.
OLED refresh ~3 Hz, weight one decimal place; smaller numeric font is
used only when required to fit. Blank readings on fault/uncalibrated.
No JSON command compatibility; retain the old sketch for rollback.

## Protocol / behaviour
ASCII newline commands STATUS, READ, TARE, CAL <kg>, EXIT. Status and
DATA fields match MDX V2.1. EXIT acknowledges and leaves the Nano available
for future commands (no REPL); OLED sampling continues. Ctrl+C cancels a
pending READ; it does not undo a requested calibration. Serial TARE/CAL
reply only when complete. Physical tare is one action per debounced press;
the button is ignored when a serial read or calibration is in progress.
Disconnect the PC logger/tester before using standalone button tare.
No serial output is sent for physical button tare, to avoid interfering
with command responses. No automatic tare at boot, reset or reconnect.

Each READ starts a fresh group: discard one ADC conversion, median of
five, span of all five. Minimum group duration 250 ms, approximately
600 ms at 10 SPS. Samples continuously collected even without READ.
History retains group extrema for at least two seconds (max 12 groups);
0.2 kg peak-to-peak threshold, resets after gap >1.5 s, ADC fault or
calibration. The Nano can report STABLE immediately on READ if it has
already observed stable standalone readings for two seconds.
TARE/CAL wait 450 ms, discard one, then use a trimmed mean of 12.
Noise and stability are not accuracy. Serial weight/noise/window use
three decimal places, raw/ span counts are retained.
A reported net weight >300 kg becomes INVALID (not gross-load
protection). CAL rejects reference masses >300 kg. ADC stuck-high,
stuck-low or rail values become INVALID with blank weight fields, and
the ADC is reset/retried. No indefinite wait on ADC.

EEPROM stores alternating checksummed calibration records, commit byte
last. Only explicit successful TARE/CAL write; no wear from reading.
The calibration belongs to this individual scale, not another scale.
If both records are corrupt, status is UNCALIBRATED. Recalibrate.
Scale is intended for engineering measurements, not a safety interlock.

## PC integration
Use MDX_Scale_Logger_v2_2.zip and Platform_Measurement_Tester_v28.zip.
Both discover Nano and existing MicroPython V2.1 samd/rp2 devices by
STATUS or REPL fallback; no XIAO firmware change required.
The tester's existing 100 kg payload limit is unchanged.
For offline testing of either physical USB scale:
    py -3.11 -m tools.platform_measurement_tester --twin --realistic --usb-scale

## Files
All files in this new standalone firmware package are new; the existing
JsonScale files are not modified. The replacement does not need
JsonScale.ino, MovingAverage.h, HX711.cpp or HX711.h.

- MDX_Scale_Nano_v1/MDX_Scale_Nano_v1.ino — application
- MDX_Scale_Nano_v1/HX711_ADC.h — HX711 driver
- MDX_Scale_Nano_v1/ScaleCalibration.h — EEPROM storage
- README.md — this file
- VALIDATION.md — verification record
- tests/test_firmware.cpp — native logic tests
- tests/stubs/Arduino.h — Arduino API stub
- tests/stubs/EEPROM.h — EEPROM stub
- tests/stubs/U8g2lib.h — OLED stub
- tests/stubs/util/atomic.h — interrupt stub

Native tests (Linux/WSL with g++), run from extracted package root:
    g++ -std=c++11 -Wall -Wextra -Werror -Itests/stubs tests/test_firmware.cpp -o /tmp/test_nano
    /tmp/test_nano
Stubs are ONLY for native tests; never copy them into the sketch folder.
