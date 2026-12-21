"""MDX V2 USB link for Nano and XIAO."""
import time

FIELDS = [
    "seq", "device_ms", "raw_counts", "span_counts", "weight_kg",
    "noise_kg", "window_span_kg", "status", "zero_counts",
    "counts_per_kg", "cal_gen", "error",
]


class Link:
    def __init__(self, port):
        self.port = port
        self.pending = bytearray()

    def receive(self, prefixes, timeout=4):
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


import math
import threading
from datetime import datetime, timezone


def decode(row, previous):
    seq = int(row["seq"])
    if seq <= previous:
        raise ValueError("Scale sequence reset or repeated. Reconnect.")
    state = row["status"]
    if state not in ("STABLE","UNSTABLE","WARMING","INVALID","UNCALIBRATED"):
        raise ValueError("Unknown scale status")
    if state in ("INVALID","UNCALIBRATED"):
        row["weight_kg"] = ""
    else:
        for key in ("weight_kg","noise_kg","window_span_kg","counts_per_kg"):
            if not math.isfinite(float(row[key])):
                raise ValueError("Invalid scale number")
        if (int(row["cal_gen"]) < 1 or not float(row["counts_per_kg"]) or row["error"]
                or min(float(row[k]) for k in ("noise_kg","window_span_kg")) < 0):
            raise ValueError("Invalid calibration or sample")
    return seq, row


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Reader(threading.Thread):
    def __init__(self, port):
        super().__init__(daemon=True)
        self.port = port
        self.stop = threading.Event()
        self.latest = None
        self.error = ""

    def run(self):
        try:
            import serial
            with serial.Serial(self.port,115200,timeout=.1,write_timeout=.5) as dev:
                link = Link(dev)
                link.attach()
                previous = -1
                while not self.stop.is_set():
                    start = time.monotonic()
                    previous, row = decode(link.read(), previous)
                    if time.monotonic()-start > 2:
                        raise TimeoutError("Late scale reply. Reconnect.")
                    self.latest = time.monotonic(), stamp(), row
                    self.stop.wait(max(0,.55-(time.monotonic()-start)))
                dev.write(b"EXIT\r\n")
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
