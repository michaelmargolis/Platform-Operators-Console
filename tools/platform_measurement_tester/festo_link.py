"""Lazy, advisory EasyIP transport using the POC Pose Sender protocol."""
import json
import ipaddress
import socket
from pathlib import Path

DEFAULT_IP="192.168.0.10"


def verify_ground_loading(root):
    path=Path(root)/"poc_config_local.json"
    if not path.is_file():
        raise ValueError("Initialize POC local configuration first")
    config=json.loads(path.read_text(encoding="utf-8-sig"))
    if config.get("selected_platform")!="platform_v2":
        raise ValueError("Select Ground-Loading Platform (platform_v2) in POC local config")
    if config.get("festo_valve0_side",{}).get("platform_v2")!="right":
        raise ValueError("This tester requires the verified ground-loading valve 0 = front right mapping")


class FestoLink:
    def __init__(self, ip, root):
        verify_ground_loading(root)
        self._open(ip)

    def _open(self, ip):
        # These imports are lazy: measurement-only mode remains standalone.
        from output.fstlib.pose_sender_logic import PressureMonitor
        from output.fstlib.easyip import EASYIP_PORT
        self.monitor=PressureMonitor(ip)
        self.address=(self.monitor.target_ip,EASYIP_PORT)
        self.socket=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:
            self.socket.setblocking(False)
            self.socket.bind(("",0))
        except BaseException:
            self.socket.close()
            raise
        self.read_error=""

    def poll(self,now):
        # A read error/timeout is advisory; the pressure command path is separate.
        try:
            for _ in range(64):
                try: data,addr=self.socket.recvfrom(2048)
                except (BlockingIOError,InterruptedError): break
                self.monitor.decode_response(data,addr[0],now)
            packet=self.monitor.make_request(now)
            if packet is not None:
                self.socket.sendto(packet,self.address)
        except Exception as ex:
            # Monitoring failure must never bypass the write path or indicate
            # actual pressure is verified. The write path has its own fault latch.
            self.read_error=str(ex)
            self.monitor.last_rx_at=None

    def actual(self,now):
        return self.monitor.actual if self.monitor.fresh(now) else None

    def send(self,words):
        if len(words)!=6:
            raise ValueError("Exactly six ground-loading pressure words required")
        self.socket.sendto(self.monitor.make_output(words),self.address)

    def close(self):
        self.socket.close()


def validate_twin_ip(ip):
    """Require an explicit numeric IPv4 address on loopback or the dev LAN."""
    try:
        addr = ipaddress.IPv4Address(ip)
    except (ipaddress.AddressValueError, ValueError):
        raise ValueError("Twin IP must be a numeric IPv4 address") from None
    dev = ipaddress.IPv4Network("192.168.1.0/24")
    if not (addr.is_loopback or (addr in dev and addr not in (dev.network_address, dev.broadcast_address))):
        raise ValueError("Twin output is restricted to loopback or 192.168.1.1–254; do not use the physical platform LAN")
    return str(addr)


class TwinFestoLink(FestoLink):
    """Use the existing EasyIP format only at the explicitly selected emulator."""
    def __init__(self, ip, root):
        self._open(validate_twin_ip(ip))


class OfflineTwinLink:
    """Exercise the identical command path without opening any sockets."""
    def __init__(self, ip, root):
        if ip != "offline":
            raise ValueError("Offline twin has no network destination")
        self.words = (0,) * 6

    def poll(self, now):
        pass

    def actual(self, now):
        return None  # don't fabricate Festo readback

    def send(self, words):
        if len(words) != 6:
            raise ValueError("Exactly six simulated pressure words required")
        self.words = tuple(words)

    def close(self):
        pass
