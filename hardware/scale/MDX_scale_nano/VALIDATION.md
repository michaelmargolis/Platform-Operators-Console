# Validation record

Base: original JsonScale.zip (2018/2019 sketch), MDX_Scale_Prototype_v2_1.zip
and Platform_Measurement_Tester_v27.zip. No existing firmware was overwritten.

- Native C++11 firmware tests compiled with g++ -Wall -Wextra -Werror.
  Passed: explicit tare/cal, rejected invalid calibration, signed 24-bit
  ADC extraction, rail saturation and stuck-low detection, generation
  recovery, interrupted EEPROM write, corrupt newest slot fallback,
  2-second stability threshold, gap reset, blank invalid fields,
  single-action physical button.
- Standalone PC logger fake serial tests: 4 passed. Direct Nano/SAMD21/
  RP2040 connection, reconnect, delayed Nano boot, fragmented responses,
  REPL fallback, calibration commands, malformed data rejection.
- Tester unittest discovery: 99 total, 74 passed, 25 skipped (PyQt5
  unavailable). Direct Nano/SAMD21/RP2040 and fallback, worker read
  and sequence checking included. Core pressure/twin tests passed.
- Actual Arduino compilation with AVR toolchain and installed U8g2,
  flash/SRAM measurements, display and USB operation remain unverified.
  No Arduino CLI, AVR compiler or U8g2 was installed in this environment.
  Native C++ stubs do not establish electrical/timing/AVR memory correctness.
- No physical scale, Windows GUI, platform actuator or live rig tested.

Before production use:
1. Compile for Nano with current U8g2; record flash and SRAM report.
2. Verify OLED and ADC with empty load; tare/calibrate known mass.
3. Confirm repeated measurements within acceptable accuracy and return
   to zero; check power/USB reconnect with mass applied.
4. Verify logger STATUS/READ/capture, calibration commands, invalid ADC
   status and reconnect. Close logger and connect tester using each scale
   separately. Confirm no false STABLE or stale data accepted on fault.
5. Test offline simulator first. Do not rely on unverified scale readings
   for movement, payload decisions or safety protections.
