"""PC-side scale console and CSV logger. Python 3 + pyserial."""
import argparse
import csv
from datetime import datetime
from pathlib import Path
import shlex
import time

FIELDS = [
    "seq", "device_ms", "raw_counts", "span_counts", "weight_kg",
    "noise_kg", "window_span_kg", "status", "zero_counts",
    "counts_per_kg", "cal_gen", "error",
]
CSV_FIELDS = [
    "timestamp", "capture_id", "elapsed_s", "label", "reference_kg",
    "error_kg",
] + FIELDS


class Link:
    def __init__(self, port):
        self.port = port
        self.pending = bytearray()

    def receive(self, prefixes, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if b"\n" not in self.pending:
                part = self.port.readline()
                if part:
                    self.pending.extend(part)
            while b"\n" in self.pending:
                line, _, rest = self.pending.partition(b"\n")
                self.pending[:] = rest
                line = line.decode("utf-8", errors="replace").strip()
                if line.startswith(prefixes):
                    return line
            if len(self.pending) > 4096:
                self.pending.clear()
        raise TimeoutError("No expected response from scale. Check USB/firmware.")

    def attach(self):
        # A Nano may reset when the USB serial port opens. An already running
        # MicroPython server can also answer directly. Never tare on attach.
        time.sleep(2.0)
        self.port.reset_input_buffer()
        self.pending.clear()
        status = None
        for timeout in (1.5, 1.0):
            self.port.write(b"STATUS\r\n")
            try:
                status = self.receive(("OK,STATUS,2,",), timeout=timeout)
                break
            except TimeoutError:
                pass
        if status:
            fields = status.split(",")
            if len(fields) != 10 or fields[3] not in ("nano", "samd", "rp2"):
                raise RuntimeError("Unsupported scale status: " + status)
            self.platform = fields[3]
        else:
            # Fall back to the original MicroPython REPL startup.
            self.port.write(b"\x03")
            time.sleep(0.15)
            self.port.write(b"\x03\r\n")
            time.sleep(0.35)
            self.port.reset_input_buffer()
            self.pending.clear()
            self.port.write(b"from scale_proto_v2 import usb; usb()\r\n")
            ready = self.receive(("OK,READY,2,",))
            self.platform = ready.split(",")[-1]
            if self.platform not in ("samd", "rp2", "nano"):
                raise RuntimeError("Unsupported scale: " + ready)
        print("OK,READY,2," + self.platform)

    def request(self, command):
        self.port.write((command + "\r\n").encode("ascii"))
        verb = command.split()[0].upper()
        prefix = "DATA," if verb == "READ" else "OK," + verb
        return self.receive((prefix, "ERR,"))

    def read(self):
        row = self.request("READ")
        if not row.startswith("DATA,"):
            raise RuntimeError(row)
        values = row.split(",")[1:]
        if len(values) != len(FIELDS):
            raise RuntimeError("Malformed DATA response: " + row)
        return dict(zip(FIELDS, values))


def capture(link, writer, out, capture_id, seconds, reference, label, period):
    start = time.monotonic()
    count = 0
    stable = 0
    while time.monotonic() - start < seconds:
        tick = time.monotonic()
        row = link.read()
        result = {
            "timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "capture_id": capture_id,
            "elapsed_s": "%.3f" % (time.monotonic() - start),
            "label": label,
            "reference_kg": "" if reference is None else reference,
            "error_kg": "",
            **row,
        }
        if row["weight_kg"] and reference is not None:
            result["error_kg"] = "%.6f" % (float(row["weight_kg"]) - reference)
        writer.writerow(result)
        out.flush()
        count += 1
        stable += row["status"] == "STABLE"
        print("%s  %s kg  noise %s kg  %s" %
              (result["elapsed_s"], row["weight_kg"] or "--",
               row["noise_kg"] or "--", row["status"]))
        remaining = min(period - (time.monotonic() - tick),
                        seconds - (time.monotonic() - start))
        if remaining > 0:
            time.sleep(remaining)
    print("Saved %d readings (%d STABLE)" % (count, stable))


HELP = """Commands:
  status                 show saved calibration
  tare                   explicit zero and save (empty scale only)
  cal 5                  calibrate with 5 kg after tare
  read                   single measurement
  capture 30 5 centre    log for 30 seconds, reference 5 kg, label centre
  capture 60 - creep     log without a reference mass
  quit                   close logger
Ctrl+C closes the logger and preserves completed CSV rows.
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", help="e.g. COM7 or /dev/ttyACM0")
    p.add_argument("--list", action="store_true", help="list serial ports")
    p.add_argument("--output", type=Path)
    p.add_argument("--period", type=float, default=0.5,
                   help="minimum seconds between sample requests")
    args = p.parse_args()
    if not 0.1 <= args.period <= 1.0:
        p.error("--period must be 0.1 to 1.0 seconds")
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        p.error("Install pyserial: python -m pip install pyserial")
    if args.list:
        for item in list_ports.comports():
            print(item.device, item.description)
        return
    if not args.port:
        p.error("Specify --port, or use --list to find it")
    path = args.output or Path(datetime.now().strftime("scale_%Y%m%d_%H%M%S.csv"))
    with serial.Serial(args.port, 115200, timeout=0.15, write_timeout=2) as ser:
        link = Link(ser)
        link.attach()
        print(link.request("STATUS"))
        with path.open("x", newline="", encoding="utf-8") as out:
            writer = csv.DictWriter(out, fieldnames=CSV_FIELDS)
            writer.writeheader()
            out.flush()
            print("CSV:", path.resolve())
            print(HELP)
            capture_id = 0
            try:
                while True:
                    try:
                        words = shlex.split(input("scale> "))
                    except ValueError as e:
                        print(e)
                        continue
                    if not words:
                        continue
                    cmd = words[0].lower()
                    if cmd == "quit":
                        break
                    if cmd in ("status", "read", "tare") and len(words) == 1:
                        print(link.request(cmd.upper()))
                    elif cmd == "cal" and len(words) == 2:
                        try:
                            mass = float(words[1])
                            if not 0 < mass < 1000:
                                raise ValueError
                        except ValueError:
                            print("Enter a positive known mass in kg")
                            continue
                        print(link.request("CAL " + str(mass)))
                    elif cmd == "capture" and len(words) >= 4:
                        try:
                            seconds = float(words[1])
                            ref = None if words[2] == "-" else float(words[2])
                            if not 0 < seconds <= 86400 or (ref is not None and
                                    not 0 <= ref < 1000):
                                raise ValueError
                        except ValueError:
                            print("Use capture seconds reference_kg label")
                            continue
                        capture_id += 1
                        capture(link, writer, out, capture_id, seconds, ref,
                                " ".join(words[3:]), args.period)
                    else:
                        print(HELP)
            except (KeyboardInterrupt, EOFError):
                print("\nStopped; CSV rows are saved.")
            finally:
                # An interrupted READ may still be running. Ctrl-C returns
                # the board to REPL without issuing a new measurement.
                try:
                    ser.write(b"EXIT\r\n" if link.platform == "nano" else b"\x03")
                except serial.SerialException:
                    pass


if __name__ == "__main__":
    main()
