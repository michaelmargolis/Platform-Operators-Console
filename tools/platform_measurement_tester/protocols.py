"""Incremental decoders for the supplied Teensy and WIT standard UART protocol."""
from dataclasses import dataclass
import math
import struct


@dataclass(frozen=True)
class EncoderFrame:
    positions: tuple[float, ...]
    millis: int


class EncoderParser:
    """Accept >,six signed mm values,millis,\n; ignore # information lines."""
    def __init__(self):
        self.buf = bytearray()
        self.errors = 0
        self.info = ""

    def feed(self, data: bytes):
        self.buf.extend(data)
        out = []
        while b"\n" in self.buf:
            line, _, rest = self.buf.partition(b"\n")
            self.buf = bytearray(rest)
            line = line.strip()
            if line.startswith(b"#"):
                self.info = line.decode("ascii", errors="replace")
                continue
            if not line:
                continue
            try:
                items = line.decode("ascii").split(",")
                if items[-1] == "":
                    items.pop()
                if len(items) != 8 or items[0] != ">":
                    raise ValueError("frame structure")
                pos = tuple(float(v) for v in items[1:7])
                stamp = int(items[7])
                # Firmware prints the unsigned millis counter with signed %ld.
                if not all(math.isfinite(v) for v in pos) or not -2**31 <= stamp < 2**32:
                    raise ValueError("non-finite or out of range")
                out.append(EncoderFrame(pos, stamp % 2**32))
            except (UnicodeError, ValueError):
                self.errors += 1
        if len(self.buf) > 256:
            self.buf.clear()
            self.errors += 1
        return out


@dataclass(frozen=True)
class WitFrame:
    kind: str
    values: tuple[float, float, float]


class WitParser:
    """WIT standard 11-byte frames; validates checksum and resynchronises."""
    SCALES = {0x51: ("accel", 16.0), 0x52: ("gyro", 2000.0),
              0x53: ("angle", 180.0)}
    TYPES = set(range(0x50, 0x5B)) | {0x5F}

    def __init__(self):
        self.buf = bytearray()
        self.errors = 0

    def feed(self, data: bytes):
        self.buf.extend(data)
        out = []
        while self.buf:
            i = self.buf.find(b"\x55")
            if i < 0:
                self.errors += 1
                self.buf.clear()
                break
            if i:
                del self.buf[:i]
                self.errors += 1
            if len(self.buf) < 2:
                break
            if self.buf[1] not in self.TYPES:
                del self.buf[0]
                self.errors += 1
                continue
            if len(self.buf) < 11:
                break
            frame = self.buf[:11]
            if sum(frame[:10]) & 0xff != frame[10]:
                del self.buf[0]
                self.errors += 1
                continue
            del self.buf[:11]
            entry = self.SCALES.get(frame[1])
            if entry:
                kind, scale = entry
                raw = struct.unpack_from("<hhh", frame, 2)
                out.append(WitFrame(kind, tuple(v * scale / 32768 for v in raw)))
        return out
