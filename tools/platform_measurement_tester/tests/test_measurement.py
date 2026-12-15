import math
import struct
import unittest

from tools.platform_measurement_tester.protocols import EncoderParser, EncoderFrame, WitParser
from tools.platform_measurement_tester.measurement import (
    axis_mapping, gravity_up, geometry, predict, tilt, History,
    encoder_window, attitude_window, comparison, grade,
)


def wit_frame(kind, values):
    p=bytes([0x55,kind])+struct.pack("<hhhh",*values,0)
    return p+bytes([sum(p)&255])


class ProtocolTests(unittest.TestCase):
    def test_encoder_fragments_and_info(self):
        p=EncoderParser()
        self.assertEqual(p.feed(b"# Hello\r\n>,1.00,-2.0,"),[])
        frames=p.feed(b"0,3.5,0,0,12345,\n>,0,0,0,0,0,0,12395,\n")
        self.assertEqual(len(frames),2)
        self.assertEqual(frames[0].positions,(1.,-2.,0.,3.5,0.,0.))
        self.assertEqual(frames[0].millis,12345)
        self.assertEqual(p.errors,0)

    def test_encoder_bad_and_signed_timestamp(self):
        p=EncoderParser()
        result=p.feed(b">,nan,0,0,0,0,0,0,\n>,0,0,0,0,0,0,-1,\ninvalid\n")
        self.assertEqual(result[0].millis,2**32-1)
        self.assertEqual(p.errors,2)

    def test_wit_signed_partial(self):
        p=WitParser()
        packet=wit_frame(0x53,[16384,-8192,4096])
        self.assertEqual(p.feed(packet[:5]),[])
        a=p.feed(packet[5:])[0]
        self.assertEqual(a.kind,"angle")
        self.assertEqual(a.values,(90.,-45.,22.5))

    def test_wit_bad_checksum_resynchronise(self):
        p=WitParser()
        bad=bytearray(wit_frame(0x53,[0,0,0])); bad[-1]^=1
        frames=p.feed(b"junk"+bad+wit_frame(0x51,[0,0,2048])+wit_frame(0x52,[0,0,0]))
        self.assertEqual([f.kind for f in frames],["accel","gyro"])
        self.assertEqual(frames[0].values,(0,0,1))
        self.assertGreater(p.errors,0)

    def test_wit_skip_other_valid(self):
        p=WitParser()
        self.assertEqual(p.feed(wit_frame(0x54,[1,2,3])),[])
        self.assertEqual(p.errors,0)


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.g=geometry({"FL":[500,500,0],"FR":[500,-500,0],"RC":[-500,0,0]})
        self.m=axis_mapping("X,Y,Z")

    def test_level(self):
        u=gravity_up((0,0,45),self.m)
        self.assertEqual(predict(50,"FL",self.g,u,u),dict.fromkeys(self.g,50.0))

    def test_roll(self):
        u=gravity_up((1,0,0),self.m)
        h=predict(50,"FL",self.g,u,(0,0,1))
        self.assertAlmostEqual(h["FR"],50-1000*math.sin(math.radians(1)))
        self.assertAlmostEqual(h["RC"],50-500*math.sin(math.radians(1)))

    def test_pitch(self):
        u=gravity_up((0,1,0),self.m)
        h=predict(50,"FL",self.g,u,(0,0,1))
        self.assertAlmostEqual(h["RC"],50+1000*math.sin(math.radians(1)))

    def test_nonlevel_datum_and_reference_invariance(self):
        u=gravity_up((1,2,90),self.m)
        z=gravity_up((0.25,-0.1,0),self.m)
        h=predict(80,"FL",self.g,u,z)
        h2=predict(h["RC"],"RC",self.g,u,z)
        for p in self.g:self.assertAlmostEqual(h[p],h2[p])

    def test_axes_rotation(self):
        u=gravity_up((1,0,0),axis_mapping("Y,-X,Z"))
        self.assertAlmostEqual(tilt(u)[1],-1)
        for v in ("X,X,Z","X,Y,-Z","X,Y","Q,Y,Z"):
            with self.assertRaises(ValueError):axis_mapping(v)

    def test_geometry_invalid(self):
        with self.assertRaises(ValueError):geometry({p:[0,0,0] for p in self.g})

    def test_vertical_offsets(self):
        g=geometry({"FL":[0,0,0],"FR":[0,100,20],"RC":[100,0,0]})
        u=gravity_up((10,0,0),self.m)
        h=predict(20,"FL",g,u,(0,0,1))
        self.assertAlmostEqual(h["FR"],20+100*math.sin(math.radians(10))+20*(math.cos(math.radians(10))-1))


class HistoryTests(unittest.TestCase):
    def test_full_window_and_stale(self):
        h=History()
        for i in range(41):h.add(i/20,EncoderFrame((float(i%2)*.1,0,0,0,0,0),i*50))
        samples=h.window(2,2)
        self.assertEqual(len(samples),41)
        self.assertAlmostEqual(encoder_window(samples,0)[1],.1)
        self.assertEqual(h.window(5,2),[])
        self.assertIsNone(h.latest(5))
        self.assertAlmostEqual(h.rate(2),20)
        self.assertEqual(h.window(2,5),[])

    def test_angle_wrap(self):
        h=History()
        for i in range(41):h.add(i/20,(179.99 if i%2 else -179.99,0,0))
        v,span=attitude_window(h.window(2,2),axis_mapping("X,Y,Z"))
        self.assertAlmostEqual(abs(tilt(v)[0]),180,places=2)
        self.assertAlmostEqual(span,.02,places=5)

    def test_gap(self):
        h=History()
        for t in (0,.05,1.9,2):h.add(t,0)
        self.assertEqual(h.window(2,2),[])


class ValidationTests(unittest.TestCase):
    def test_comparison(self):
        base={"reference":"FL","geometry":"g","axis_map":"X,Y,Z","roll_deg":0,"pitch_deg":0,
              "zero_roll_deg":0,"zero_pitch_deg":0,"height_FR_mm":15}
        check={**base,"reference":"FR","encoder_height_mm":16.5}
        self.assertEqual(comparison(base,check),(15,1.5,"Acceptable <=2 mm"))
        self.assertEqual(grade(-2.1),"Investigate >2 mm")
        for change in ({"reference":"FL"},{"pitch_deg":.2},{"geometry":"other"},{"axis_map":"Y,-X,Z"}):
            with self.assertRaises(ValueError):comparison(base,{**check,**change})


if __name__=="__main__":
    unittest.main()
