import csv
import os
import tempfile
import sys
import threading
import types
from collections import deque
import unittest
from pathlib import Path
from unittest.mock import patch
from tools.platform_measurement_tester.scale_link import Link,Reader,decode,stamp
from tools.platform_measurement_tester.festo_link import OfflineTwinLink
from tools.platform_measurement_tester.distance import calibration_source_allowed
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PyQt5.QtWidgets import QApplication,QMessageBox
    from tools.platform_measurement_tester.app import Tester
except ImportError:
    QApplication=None


class LinkTest(unittest.TestCase):
    def test_read(self):
        class Port:
            parts=[b"READ\r\nDATA,4,34,567,",b"3,75.5,0.003,0.01,STABLE,1,1000,3,\r\n"]
            def write(self,s): self.command=s
            def readline(self): return self.parts.pop(0)
        p=Port()
        row=Link(p).read()
        self.assertEqual(p.command,b"READ\r\n")
        self.assertEqual(decode(row,3)[0],4)
        with self.assertRaises(ValueError):decode(row,4)
        with self.assertRaises(ValueError):decode(dict(row,weight_kg="nan"),3)

    def test_direct_server_and_reconnect(self):
        for platform in ("nano", "samd", "rp2"):
            class Port:
                def __init__(self):
                    self.parts=deque([b"OK,READY,2,nano\r\n"])
                    self.commands=[]
                def reset_input_buffer(self): self.parts.clear()
                def write(self, data):
                    self.commands.append(data)
                    if data==b"STATUS\r\n":
                        self.parts.extend([b"STATUS\r\nOK,STATUS,2,",
                            (platform+",CALIBRATED,1,11230.65,50,2,0.20\r\n").encode()])
                    elif data==b"READ\r\n":
                        self.parts.append(b"DATA,1,2000,500,2,50.000,0.001,0.020,STABLE,1,11230.65,2,\r\n")
                def readline(self): return self.parts.popleft() if self.parts else b""
            port=Port()
            with patch("time.sleep"):
                for _ in range(2):
                    link=Link(port)
                    link.attach()
                    self.assertEqual(link.platform,platform)
                    self.assertEqual(decode(link.read(),-1)[1]["weight_kg"],"50.000")
            self.assertEqual(port.commands,[b"STATUS\r\n",b"READ\r\n"]*2)

    def test_worker_boot_and_read(self):
        reader = Reader("COM42")
        class FakePort:
            def __init__(self):
                # An already running main.py may have emitted READY before
                # the host connects. If STATUS does not answer, restart it.
                self.pending=deque([b"OK,READY,2,samd\r\n"])
                self.commands=[]
                self.closed=False
            def __enter__(self):return self
            def __exit__(self,*_):self.closed=True
            def reset_input_buffer(self):self.pending.clear()
            def write(self,data):
                self.commands.append(data)
                if data==b"from scale_proto_v2 import usb; usb()\r\n":
                    self.pending.extend([b">>> "+data,b"OK,READY,2,",b"samd\r\n"])
                elif data==b"READ\r\n":
                    self.pending.extend([b"READ\r\nDATA,8,345,123456,4,",
                        b"62.0,0.003,0.02,STABLE,10,2000,2,\r\n"])
                    reader.stop.set()
            def readline(self):return self.pending.popleft() if self.pending else b""
        port=FakePort()
        serial=types.ModuleType("serial")
        with patch.dict(sys.modules,{"serial":serial}), patch.object(
                serial,"Serial",create=True,return_value=port) as open_port:
            reader.start()
            reader.join(9)
            self.assertFalse(reader.is_alive())
            self.assertFalse(reader.error, reader.error)
            open_port.assert_called_once_with("COM42",115200,timeout=.1,write_timeout=.5)
        self.assertTrue(port.closed)
        self.assertEqual(port.commands,[b"STATUS\r\n",b"STATUS\r\n",b"\x03",b"\x03\r\n",
            b"from scale_proto_v2 import usb; usb()\r\n",b"READ\r\n",b"EXIT\r\n"])
        row=reader.latest[2]
        self.assertEqual(row["weight_kg"],"62.0")
        self.assertEqual(row["status"],"STABLE")
        self.assertEqual(row["cal_gen"],"2")


@unittest.skipUnless(QApplication,"Qt required")
class WeightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_scale(self):
        for scenario in (None,"nominal"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as d, patch(
                "time.monotonic",side_effect=lambda:now[0]),patch.object(
                QMessageBox,"question",return_value=QMessageBox.Yes),patch.object(
                QMessageBox,"warning",return_value=QMessageBox.Yes):
                now=[1000.]
                w=Tester(Path(d)/"settings.json",twin=True,realistic=scenario)
                w.timer.stop()
                s,p=w.weight,w.pressure
                def ticks(n):
                    for _ in range(n):
                        now[0]+=.051
                        w._tick()
                try:
                    self.assertFalse(s.active)
                    s.toggle.click()
                    s.mass.setValue(75.5)
                    ticks(2)
                    self.assertFalse(s.payload.isEnabled())
                    ticks(55)
                    s.payload.click()
                    ticks(1)
                    s.mass.setValue(0)
                    s.apply.click()
                    self.assertEqual(p.payload.value(),75.5)
                    s.fault.setChecked(True)
                    ticks(3)
                    self.assertFalse(s.payload.isEnabled())
                    self.assertNotIn("scale_weight_kg",s.meta(now[0]))
                    self.assertEqual(s.meta(now[0])["payload_measured_kg"],75.5)
                    p.payload.setValue(0)
                    self.assertIsNone(s.used)
                    s.fault.setChecked(False)
                    s.platform.setChecked(True)
                    s.mass.setValue(19)
                    ticks(70)
                    p._arm()
                    self.assertTrue(p.armed)
                    p._manual()
                    ticks(180)
                    self.assertFalse(s.confirm.isEnabled())
                    s.mass.setValue(41.25)
                    ticks(65)
                    self.assertTrue(s.confirm.isEnabled(),p.controller.status)
                    s.confirm.click()
                    ticks(1)
                    s.record.click()
                    ticks(1)
                    with w.recording.snapshot_path.open() as f:
                        r=next(csv.DictReader(f))
                    self.assertEqual(r["kind"],"platform_mass")
                    self.assertEqual(r["scale_source"],"simulated")
                    self.assertEqual(float(r["platform_mass_kg"]),41.25)
                    for k in ("encoder_height_mm","roll_delta_deg","pitch_delta_deg","command_mbar_0"):
                        self.assertTrue(r[k])
                finally:w.close()

    def test_usb_scale_requires_offline_twin(self):
        with tempfile.TemporaryDirectory() as d:
            for kwargs in ({},{"live":True},{"twin":True,"twin_ip":"127.0.0.1"}):
                with self.subTest(kwargs=kwargs),self.assertRaisesRegex(ValueError,"USB scale rehearsal"):
                    Tester(Path(d)/"settings.json",usb_scale=True,**kwargs)

    def test_real_usb_source_in_offline_simulator(self):
        class FakeReader:
            def __init__(self,port):
                self.port=port
                self.latest=None
                self.error=""
                self.stop=threading.Event()
                self.started=False
            def start(self):self.started=True
            def is_alive(self):return self.started and not self.stop.is_set()
        for scenario in (None,"nominal"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as d, patch(
                "time.monotonic",side_effect=lambda:now[0]),patch.object(
                QMessageBox,"question",return_value=QMessageBox.Yes),patch.object(
                QMessageBox,"warning",return_value=QMessageBox.Yes),patch(
                "tools.platform_measurement_tester.weight.Reader",side_effect=FakeReader) as factory,patch(
                "socket.socket",side_effect=AssertionError("Offline rehearsal must not open a socket")):
                now=[1000.]
                w=Tester(Path(d)/"settings.json",twin=True,realistic=scenario,usb_scale=True)
                w.timer.stop()
                s,p=w.weight,w.pressure
                seq=[0]
                def feed(kg,state="STABLE"):
                    seq[0]+=1
                    s.reader.latest=(now[0],stamp(),dict(seq=seq[0],weight_kg=kg,noise_kg=.003,
                        window_span_kg=.02, status=state,cal_gen=7,zero_counts=-100,counts_per_kg=5000,error=""))
                def ticks(n,kg=None):
                    for i in range(n):
                        now[0]+=.051
                        if kg is not None and i%10==0:feed(kg)
                        w._tick()
                try:
                    self.assertTrue(w.twin)
                    self.assertTrue(s.use_usb)
                    self.assertIn("REAL USB SCALE",w.windowTitle())
                    self.assertIs(w.link_factory,OfflineTwinLink)
                    self.assertFalse(s.active)
                    factory.assert_not_called()
                    s.port.setEditText("COM42")
                    w.iport.setEditText("COM42")  # simulated IMU occupies no port
                    s.toggle.click()
                    factory.assert_called_once_with("COM42")
                    self.assertTrue(s.reader.started)
                    s.mass.setValue(99)  # cannot generate synthetic weight
                    ticks(3)
                    self.assertEqual(s.sample(now[0]),("Waiting",None))
                    feed(75.5,"WARMING")
                    ticks(1)
                    self.assertFalse(s.payload.isEnabled())
                    ticks(1,75.5)
                    s.payload.click()
                    ticks(1)
                    s.apply.click()
                    self.assertEqual(p.payload.value(),75.5)
                    self.assertEqual(s.meta(now[0])["payload_source"],"USB")
                    self.assertEqual(s.meta(now[0])["payload_cal_gen"],7)
                    ticks(45)  # real USB sample goes stale
                    self.assertFalse(s.payload.isEnabled())
                    self.assertEqual(s.meta(now[0])["scale_status"],"STALE")
                    self.assertNotIn("scale_weight_kg",s.meta(now[0]))
                    self.assertEqual(p.payload.value(),75.5)
                    s.reader.error="USB disconnected"
                    ticks(1)
                    self.assertFalse(s.payload.isEnabled())
                    self.assertNotIn("scale_weight_kg",s.meta(now[0]))
                    previous=s.reader
                    s.toggle.click()
                    self.assertTrue(previous.stop.is_set())
                    ticks(1)
                    self.assertEqual(s.meta(now[0])["scale_source"],"")
                    s.toggle.click()
                    self.assertIsNot(s.reader,previous)
                    self.assertEqual(s.sample(now[0]),("Waiting",None))
                    p.payload.setValue(0)
                    self.assertIsNone(s.used)
                    s.platform.setChecked(True)
                    ticks(70,19)
                    p._arm()
                    self.assertTrue(p.armed)
                    self.assertIsInstance(p.link,OfflineTwinLink)
                    p._manual()
                    ticks(180,19)
                    self.assertFalse(s.confirm.isEnabled())
                    ticks(65,41.25)
                    self.assertTrue(s.confirm.isEnabled(),p.controller.status)
                    self.assertIn("simulated",s.confirm.text())
                    s.confirm.click()
                    ticks(1,41.25)
                    s.record.click()
                    with w.recording.snapshot_path.open() as f:
                        r=next(csv.DictReader(f))
                    self.assertEqual(r["kind"],"platform_mass")
                    self.assertEqual(r["measurement_source"],"simulated")
                    self.assertEqual(r["scale_source"],"USB")
                    self.assertEqual(r["platform_source"],"USB")
                    self.assertEqual(float(r["platform_mass_kg"]),41.25)
                    self.assertEqual(r["test_endpoint"],"offline")
                    self.assertFalse(calibration_source_allowed(r["measurement_source"],False))
                    with w.recording.stream_path.open() as f:
                        rows=list(csv.DictReader(f))
                    self.assertTrue(rows)
                    self.assertTrue(all(r["measurement_source"]=="simulated" for r in rows))
                    self.assertTrue(any(r["scale_source"]=="USB" and r["scale_weight_kg"] for r in rows))
                finally:w.close()

    def test_usb_readout_does_not_grow_window_and_rounds_noise(self):
        """Keep a constrained viewport usable as USB status changes."""
        import time
        class FakeReader:
            def __init__(self,port):
                self.port=port
                self.latest=None
                self.error=""
                self.stop=threading.Event()
                self.started=False
            def start(self):self.started=True
            def is_alive(self):return self.started and not self.stop.is_set()
        with tempfile.TemporaryDirectory() as d, patch(
                "tools.platform_measurement_tester.weight.Reader",side_effect=FakeReader):
            w=Tester(Path(d)/"settings.json",twin=True,realistic="nominal",usb_scale=True)
            w.timer.stop()
            s=w.weight
            try:
                w.show()
                w.tabs.setCurrentWidget(s)
                w.resize(800,600)
                self.app.processEvents()
                initial=w.size()
                initial_min=w.minimumSizeHint()
                self.assertEqual((initial.width(),initial.height()),(800,600))
                self.assertGreater(w.tab_scroll.verticalScrollBar().maximum(),0)
                self.assertTrue(w.global_hold.isVisible())
                self.assertTrue(w.global_floor.isVisible())
                self.assertFalse(w.tab_scroll.isAncestorOf(w.global_hold))
                s.port.setEditText("COM42")
                s.toggle.click()
                for raw,display in (("0.003737339303","0.00 kg"),
                                    ("0.006","0.01 kg"),("0.026","0.03 kg"),
                                    ("","—")):
                    now=time.monotonic()
                    data=dict(seq=1,weight_kg="75.5" if raw else "",
                              noise_kg=raw,window_span_kg=".02",cal_gen=7,
                              status="STABLE" if raw else "INVALID",
                              error="" if raw else "ADC timeout")
                    s.reader.latest=(now,stamp(),data)
                    s.update_sample(now,{})
                    self.app.processEvents()
                    self.assertIn("Noise "+display,s.info.text())
                    self.assertEqual(s.meta(now)["scale_noise_kg"],raw)
                    self.assertEqual(w.size(),initial)
                    self.assertEqual(w.minimumSizeHint(),initial_min)
                s.reader.error="Scale disconnected: "+("very long serial error detail "*30)
                s.update_sample(time.monotonic(),{})
                self.app.processEvents()
                self.assertEqual(w.size(),initial)
                self.assertIn("very long serial error detail",s.display.toolTip())
                s.toggle.click()
                s.update_sample(time.monotonic(),{})
                self.app.processEvents()
                self.assertEqual(w.size(),initial)
                self.assertTrue(w.global_hold.isVisible())
            finally:w.close()
