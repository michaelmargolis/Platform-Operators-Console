import unittest
from collections import deque
from unittest.mock import patch
from scale_logger_v2 import Link

class Port:
    def __init__(self, platform, active=True):
        self.platform=platform
        self.active=active
        self.parts=deque([b"OK,READY,2,nano\n"])
        self.commands=[]
    def reset_input_buffer(self):
        self.parts.clear()
    def write(self,data):
        self.commands.append(data)
        if data==b"STATUS\r\n" and self.active:
            self.parts.extend([b"STATUS\r\nOK,STATUS,2,",
                (self.platform+",CALIBRATED,5,11230.650,50,2,0.20\r\n").encode()])
        elif data==b"from scale_proto_v2 import usb; usb()\r\n":
            self.active=True
            self.parts.extend([b">>> "+data,b"OK,READY,2,",self.platform.encode()+b"\r\n"])
        elif data==b"READ\r\n":
            self.parts.extend([b"DATA,1,100,567,3,50.000,0.003,",
                               b"0.020,STABLE,5,11230.650,2,\r\n"])
        elif data==b"TARE\r\n":
            self.parts.append(b"OK,TARE,6,3,3\r\n")
        elif data==b"CAL 50\r\n":
            self.parts.append(b"OK,CAL,11230.650,50,4\r\n")
    def readline(self):
        return self.parts.popleft() if self.parts else b""

class LinkTests(unittest.TestCase):
    def test_direct_and_reconnect(self):
        for platform in ("nano","samd","rp2"):
            port=Port(platform)
            for _ in range(2):
                with patch("time.sleep"):
                    link=Link(port);link.attach()
                self.assertEqual(link.platform,platform)
                self.assertEqual(link.read()["weight_kg"],"50.000")
            self.assertEqual(port.commands,[b"STATUS\r\n",b"READ\r\n"]*2)
    def test_repl_fallback_and_commands(self):
        for platform in ("samd","rp2"):
            port=Port(platform,False)
            with patch("time.sleep"):
                link=Link(port);link.attach()
            self.assertEqual(link.platform,platform)
            self.assertEqual(port.commands,[b"STATUS\r\n",b"STATUS\r\n",b"\x03",b"\x03\r\n",
                b"from scale_proto_v2 import usb; usb()\r\n"])
            self.assertEqual(link.request("TARE"),"OK,TARE,6,3,3")
            self.assertEqual(link.request("CAL 50"),"OK,CAL,11230.650,50,4")
            self.assertEqual(link.read()["status"],"STABLE")
    def test_delayed_nano(self):
        port=Port("nano",False)
        original=port.write
        def write(data):
            if data==b"STATUS\r\n" and port.commands:
                port.active=True
            original(data)
        with patch.object(port,"write",side_effect=write),patch("time.sleep"):
            link=Link(port);link.attach()
        self.assertEqual(link.platform,"nano")
        self.assertEqual(port.commands,[b"STATUS\r\n",b"STATUS\r\n"])

    def test_invalid_fields(self):
        port=Port("nano")
        link=Link(port)
        with patch.object(port,"write"),patch.object(link,"receive",return_value="DATA,1,1"):
            with self.assertRaises(RuntimeError):link.read()
if __name__=="__main__":unittest.main()
