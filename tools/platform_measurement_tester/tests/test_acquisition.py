import socket
import time
import unittest
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch
from tools.platform_measurement_tester.acquisition import TcpInput, SerialInput
from tools.platform_measurement_tester.protocols import EncoderParser


class TcpTest(unittest.TestCase):
    def test_loopback_read_and_close(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1",0))
            server.listen(1)
            source=TcpInput("127.0.0.1",server.getsockname()[1])
            try:
                conn,_=server.accept()
                with conn:
                    self.assertEqual(source.read(),b"")
                    conn.sendall(b">,1,2,3,4,5,6,123,\n")
                    p=EncoderParser(); frames=[]
                    for _ in range(20):
                        frames+=p.feed(source.read())
                        if frames:break
                        time.sleep(.01)
                    self.assertEqual(frames[0].positions,(1,2,3,4,5,6))
                    source.configure_encoder()
                    conn.settimeout(1)
                    data=b""
                    while len(data)<7: data+=conn.recv(64)
                    self.assertEqual(data,b"P2\nI50\n")
                for _ in range(20):
                    try: source.read()
                    except ConnectionError: break
                    time.sleep(.01)
                else: self.fail("TCP disconnect not detected")
            finally: source.close()

class SerialTest(unittest.TestCase):
    def test_serial_transport_mock(self):
        device=Mock()
        device.in_waiting=5
        device.read.return_value=b"hello"
        factory=Mock(return_value=device)
        with patch.dict(sys.modules, {"serial":SimpleNamespace(Serial=factory)}):
            source=SerialInput("COM5",57600)
            self.assertEqual(source.read(),b"hello")
            device.read.assert_called_once_with(5)
            factory.assert_called_once_with("COM5",baudrate=57600,timeout=0,write_timeout=.25)
            source.configure_encoder()
            device.write.assert_called_once_with(b"P2\nI50\n")
            source.close()
            device.close.assert_called_once()
