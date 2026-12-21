# MDX Scale Logger v2.2 (Nano and XIAO)

Requires Python 3 and pyserial (`python -m pip install pyserial`).
Copy scale_logger_v2.py to the PC directory containing your previous logger
(overwrite it), or extract this ZIP into a new directory. No changes to the
three MicroPython firmware modules or existing calibration files are needed.

Close Thonny, Arduino Serial Monitor and Platform Measurement Tester first.
Connect the Nano with MDX_Scale_Nano_v1 firmware or the existing V2.1 XIAO.
Run:

    python scale_logger_v2.py --list
    python scale_logger_v2.py --port COM7

The logger probes STATUS at 115200 after a reset allowance. It recognizes
nano/samd/rp2; if no status arrives it starts the V2 MicroPython server
using the existing Ctrl+C/import handshake. Never tares on connect.
Commands: status, read, tare, cal 50, capture 30 50 centre, quit.
Tare explicitly with an empty scale before calibration. Use a known
reference mass within the particular scale's verified capacity. The Nano
rejects references above 300 kg; do not exceed qualified mechanical loads.
Existing capture format and precision are unchanged.

Changed relative to the V2.1 package: scale_logger_v2.py.
Added: README_logger_v2_2.md, test_scale_logger.py.
No device files in this standalone PC logger update.
Run python -m unittest test_scale_logger -v for fake-serial tests.
