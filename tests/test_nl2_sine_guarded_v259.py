# test_nl2_sine_guarded_v259.py ver 1
"""Vertical-bank correction, opt-in compatibility and offline delivery parity.

Run: python -m unittest tests.test_nl2_sine_guarded_v259 -v
Synthetic telemetry, temporary catalogues and null/blocked network output only.
The synthetic qualification fixture is not evidence for a physical ride.
"""
from copy import deepcopy
from dataclasses import replace
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from sims.nolimits2 import angular_cues as cues, ride_config

ROOT = Path(__file__).resolve().parents[1]
RG = 0.6 / math.pi
PG = 0.6
AXES = (0.12, -0.23, 0.34, -0.45, 0.56, -0.67)


def multiply(a, b):
    x, y, z, w = a
    X, Y, Z, W = b
    return (w*X+x*W+y*Z-z*Y, w*Y-x*Z+y*W+z*X,
            w*Z+x*Y-y*X+z*W, w*W-x*X-y*Y-z*Z)


def attitude(pitch_degrees, bank_degrees=37.0, yaw_degrees=0.0):
    pitch, bank, yaw = map(math.radians, (pitch_degrees, bank_degrees, yaw_degrees))
    p = (math.sin(pitch/2), 0., 0., math.cos(pitch/2))
    r = (0., 0., math.sin(bank/2), math.cos(bank/2))
    y = (0., math.sin(yaw/2), 0., math.cos(yaw/2))
    return multiply(y, multiply(p, r))


def mapped(quaternion, mode=cues.SINE_GUARDED, axes=AXES):
    return cues.map_angular_cue(axes, quaternion, mode, roll_gain=RG, pitch_gain=PG)


class GuardedCueMathTests(unittest.TestCase):
    def test_modes_are_opt_in_and_keep_existing_order_and_defaults(self):
        from tools.nl2_dynamic_profiles.__main__ import parser
        from tools.sim_player.tuning import ExperimentSettings
        from tools.sim_player import angular_cues as analyzer
        self.assertEqual(cues.MODES[:3], ('euler', 'sine', 'gravity'))
        self.assertEqual(cues.MODES[3:], ('sine_guarded',))
        self.assertEqual(set(cues.MODES), ride_config.CUES)
        self.assertIs(analyzer.map_angular_cue, cues.map_angular_cue)
        self.assertEqual(ExperimentSettings().cue_mode, cues.EULER)
        self.assertEqual(ExperimentSettings(cue_mode=cues.SINE_GUARDED).cue_mode, cues.SINE_GUARDED)
        self.assertEqual(parser().parse_args(['capture']).cue, 'auto')
        self.assertEqual(parser().parse_args(['capture', '--cue', cues.SINE_GUARDED]).cue,
                         cues.SINE_GUARDED)

    def test_five_other_axes_are_exactly_preserved_including_unclamped_pitch(self):
        axes = (.12, -.23, 1.34, -.45, -1.56, -.67)
        for pitch in (0., 72., 82., 89.999999, 90., 90.000001, 180.):
            for yaw in (-170., 0., 170.):
                with self.subTest(pitch=pitch, yaw=yaw):
                    result = mapped(attitude(pitch, yaw_degrees=yaw), axes=axes)
                    self.assertEqual(tuple(result[i] for i in (0, 1, 2, 4, 5)),
                                     tuple(axes[i] for i in (0, 1, 2, 4, 5)))

    def test_normal_bank_is_bit_identical_to_existing_sine(self):
        for pitch in np.linspace(-cues.VERTICAL_BLEND_START_DEG+.01,
                                  cues.VERTICAL_BLEND_START_DEG-.01, 17):
            for bank in range(-360, 361, 15):
                q = attitude(pitch, bank, 123.)
                self.assertEqual(mapped(q), mapped(q, cues.SINE))

    def test_inner_region_is_roll_only_gravity_at_both_verticals(self):
        for vertical in (-90., 90., 270.):
            for delta in (-.01, 0., .01):
                for bank in (-179., -90., -1., 0., 1., 90., 179.):
                    q = attitude(vertical+delta, bank)
                    result = mapped(q)
                    self.assertEqual(result[3], mapped(q, cues.GRAVITY)[3])
                    self.assertEqual(result[4], AXES[4])
                    self.assertLess(abs(result[3]), RG*math.radians(.011))
        self.assertEqual(cues.guarded_sine_roll(0., 0., roll_gain=RG), 0.)

    def test_numerically_indeterminate_bank_cannot_create_a_large_roll_pulse(self):
        # At this pitch the physical orientations differ by under 0.000002 deg,
        # although the legacy sine-bank commands differ by 2*RG.
        q1, q2 = attitude(89.999999, 90.), attitude(89.999999, -90.)
        old = abs(mapped(q1, cues.SINE)[3]-mapped(q2, cues.SINE)[3])
        new = abs(mapped(q1)[3]-mapped(q2)[3])
        self.assertGreater(old, .38)
        self.assertLess(new, 1.e-8)

    def test_blend_boundaries_are_continuous_with_matching_first_derivatives(self):
        step = 1.e-4
        for boundary in (cues.VERTICAL_BLEND_START_DEG, cues.VERTICAL_BLEND_FULL_DEG):
            for sign in (-1., 1.):
                center = sign*boundary
                left, value, right = [mapped(attitude(center+d))[3]
                                      for d in (-step, 0., step)]
                with self.subTest(boundary=center):
                    self.assertLess(abs(left-value), 1.e-6)
                    self.assertLess(abs(right-value), 1.e-6)
                    self.assertAlmostEqual((value-left)/step, (right-value)/step, delta=2.e-6)

    def test_quaternion_sign_scale_and_world_yaw_do_not_change_roll(self):
        for pitch in (0., 75., 82., 89.99999, 90., 94., 180.):
            base = mapped(attitude(pitch))
            for yaw in (-179., -90., 0., 90., 179.):
                q = attitude(pitch, yaw_degrees=yaw)
                for scale in (-3., -1., .3, 1., 2.7):
                    value = mapped(tuple(scale*v for v in q))
                    np.testing.assert_allclose(value, base, atol=2.e-14, rtol=0.)

    def test_full_pitch_turn_remains_finite_and_continuous(self):
        roll = np.array([mapped(attitude(p))[3] for p in np.linspace(0., 360., 3601)])
        self.assertTrue(np.isfinite(roll).all())
        self.assertLessEqual(np.max(np.abs(roll)), RG)
        self.assertLess(np.max(np.abs(np.diff(roll))), .004)
        self.assertAlmostEqual(roll[0], roll[-1])

    def test_legacy_euler_and_gravity_semantics_are_unchanged(self):
        self.assertEqual(mapped(None, cues.EULER), AXES)
        # Gravity still intentionally remaps pitch; sine still preserves it
        # with its established final normalised-axis clamp.
        q = attitude(30., 0.)
        self.assertAlmostEqual(mapped(q, cues.GRAVITY)[4], -.3)
        self.assertEqual(mapped(q, cues.SINE)[4], AXES[4])
        axes = (*AXES[:4], 1.5, AXES[5])
        self.assertEqual(mapped(q, cues.SINE, axes)[4], 1.)
        self.assertEqual(mapped(q, cues.SINE_GUARDED, axes)[4], 1.5)

    def test_invalid_mode_axes_and_quaternions_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Unknown experimental'):
            mapped(attitude(0.), 'unknown')
        with self.assertRaisesRegex(ValueError, 'Six normalized'):
            mapped(attitude(0.), axes=AXES[:5])
        for q in ((0., 0., 0., 0.), (math.nan, 0., 0., 1.),
                  (0., math.inf, 0., 1.), (0., 0., 1.)):
            with self.subTest(q=q), self.assertRaises(ValueError):
                mapped(q)


class GuardedCueDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        isolation = patch.dict(os.environ, {'POC_RIDE_VARIANTS_DIR': str(self.directory/'isolated')})
        isolation.start()
        self.addCleanup(isolation.stop)

    def test_production_adapter_uses_shared_correction_and_preserves_other_axes(self):
        from sims.nolimits2 import config
        from sims.nolimits2.sim import Sim
        from tests.test_nolimits2_adapter import FakeNL2Client, telemetry
        from tools.nl2_sync_benchmark.pipeline import NoNetwork
        with NoNetwork() as guard:
            sim = Sim(client=FakeNL2Client())
            sim._yaw_rate_from_quaternion = lambda *_: .2
            for pitch in (65., 78., 89.999999, 90.000001):
                q = attitude(pitch, 89.)
                tm = telemetry(quaternion=q, gy=1.)
                sim._angular_cue_mode = cues.EULER
                original = sim._transform_from_telemetry(tm)
                sim._angular_cue_mode = cues.SINE_GUARDED
                corrected = sim._transform_from_telemetry(tm)
                expected = cues.map_angular_cue(original, sim._normalize_quaternion(*q),
                    cues.SINE_GUARDED,
                    roll_gain=(float(config.TELEMETRY_INTENSITY_FACTOR)*float(config.ROLL_SCALE)/math.pi),
                    pitch_gain=(float(config.TELEMETRY_INTENSITY_FACTOR)*float(config.PITCH_SCALE)*.6))
                self.assertEqual(corrected, expected)
                self.assertEqual(tuple(corrected[i] for i in (0, 1, 2, 4, 5)),
                                 tuple(original[i] for i in (0, 1, 2, 4, 5)))
            self.assertEqual(guard.attempts, 0)

    def test_official_package_roundtrip_keeps_cue_and_candidate_status(self):
        from core.dynamic_import import import_candidate
        from core.dynamic_profiles import DynamicDeployment
        from sims.nolimits2.variant_store import VariantStore
        from tools.nl2_dynamic_profiles.package import prepare_bundle
        from tools.nl2_sync.profile import DynamicProfile, digest_json
        from tests.test_dynamic_roll_extension_v258 import runtime_fixture
        from tools.nl2_sync_benchmark.pipeline import NoNetwork
        root, source, catalog, globals_snapshot, original = runtime_fixture(self.directory, 'flyingbeast')
        metadata = deepcopy(original.metadata)
        metadata['processing']['base_variant']['angular_cue'] = cues.SINE_GUARDED
        identity = deepcopy(original.identity)
        identity['processing_sha256'] = digest_json(metadata['processing'])
        corrected = DynamicProfile(original.time, original.gains, original.fallback, identity, metadata)
        (source/'profile.json').unlink()
        corrected.save(source/'profile.json')
        initial = VariantStore.load('platform_v2', directory=catalog).entries()
        with NoNetwork() as guard:
            package, relative, _ = prepare_bundle(source, 'Flying Beast [Guarded Roll6 Test]',
                export_dir=self.directory/'exports', token='aabbccdd0259')
            label, imported = import_candidate(package, platform_key='platform_v2', root=root, catalog_dir=catalog)
            store = VariantStore.load('platform_v2', directory=catalog)
            self.assertEqual(store.entries()[:len(initial)], initial)
            self.assertEqual(store.entry(label)['angular_cue'], cues.SINE_GUARDED)
            self.assertEqual(store.entry(label)['status'], 'candidate')
            self.assertEqual(imported, relative)
            deployed = DynamicDeployment.load(label=label, relative=imported, platform='platform_v2',
                park='flyingbeast', live_variant=store.snapshot(label), global_settings=globals_snapshot, root=root)
            self.assertEqual(deployed.profile.to_dict(), corrected.to_dict())
            self.assertEqual(guard.attempts, 0)

    def test_saved_raw_analyzer_and_visualizer_parity_through_vertical(self):
        from tools.nl2_dynamic_profiles.replay import prepare, processing_identity
        from tools.nl2_dynamic_profiles.evaluate import calculate, diagnostic_rows
        from tools.nl2_sync.matcher import Reference
        from tools.nl2_sync.profile import DynamicProfile, GROUND_LOADING_ROLL_6X_POLICY
        from tools.nl2_sync_benchmark.pipeline import NoNetwork
        from tools.nl2_timing_study.analysis import read_trial
        from tools.nl2_timing_study.common import SCHEMA, sha256, write_json, write_table
        from tools.sim_player.dynamic_optimization import Geometry
        from tools.sim_player.dynamic_review import ReviewSpec, build_recording
        from tools.sim_player.settings import VisualizerSettings
        from tools.sim_player.twin_output import ReplayTwinOutput
        raw = self.directory/'vertical_timing.csv'
        trial = self.directory/'vertical_trial.json'
        rows = []
        for i, phase in enumerate(np.arange(0., 4.0001, .05)):
            t = 2.25+phase
            quaternion = attitude(60.+15.*phase)
            row = dict(elapsed_s=t, receive_monotonic_s=100.+t, process_monotonic_s=100.+t+.01,
                send_monotonic_s=100.+t-.002, send_end_monotonic_s=100.+t-.0018, rtt_ms=2., queue_delay_ms=10.,
                phase='riding', state=3, frame=i*3, coaster_index=0, train=0, car=0, seat=0, view_mode=1,
                speed=5., pos_x=5.*phase, pos_y=10., pos_z=0., g_force_x=0., g_force_y=1., g_force_z=0.,
                is_duplicate_frame=0, request_id=i)
            row.update(zip(('quat_x', 'quat_y', 'quat_z', 'quat_w'), quaternion))
            rows.append(row)
        write_table(raw, rows)
        write_json(trial, dict(schema=SCHEMA, status='complete', started_utc='synthetic', finished_utc='synthetic',
            ride='Blackbird', park_key='blackbird', repeat=1, warmup=False, machine={'label':'synthetic'},
            conditions='synthetic unit test only', park_sha256='a'*64, nl2_version='2.6.8.1',
            view_identity=[0, 0, 0, 0, 1], departure_station=[0, 0], epoch_monotonic_s=100.,
            marks=dict(dispatch_tx=2., first_motion=2.25, view_train_departed=2.75, view_train_returned=6.25),
            files={'timing':raw.name}, file_sha256={'timing':sha256(raw)}, quality_issues=[]))
        trace = read_trial(trial)
        reference = Reference.from_trace(trace)
        folder = self.directory/'review'
        folder.mkdir()
        np.savez_compressed(folder/'reference.npz', time_s=reference.time, xyz_m=reference.xyz,
                            quaternion_xyzw=reference.quat, speed_mps=reference.speed)
        class MemorySender:
            def __init__(self, **kwargs):
                self.enabled = True
                self.last_error = ''
                self.packets = []
            def send_snapshot(self, **packet):
                self.packets.append(packet)
                return True
            def close(self):
                self.enabled = False
        with NoNetwork() as guard:
            series = prepare(ROOT, trace, trace, 'platform_v2', cues.SINE_GUARDED)
            identity, context = processing_identity(ROOT, series, 'platform_v2', 0., sha256(folder/'reference.npz'))
            profile = DynamicProfile([0., 2., 4.], [[.5, .5, .5, 6., .5, .5]]*3,
                [.1]*6, identity, dict(name='Synthetic guarded review', target='strict', reference_file='reference.npz',
                    processing=context, qualification='synthetic_only', gain_policy=GROUND_LOADING_ROLL_6X_POLICY,
                    source_captures=[dict(trial=trace.name, timing_sha256=sha256(raw))]))
            profile.save(folder/'profile.json')
            data = calculate(series, Geometry('platform_v2', 0.), profile)
            write_table(folder/(trace.name+'_dynamic_diagnostics.csv'), list(diagnostic_rows(data, series)))
            spec = ReviewSpec(folder/'profile.json', trace.name)
            saved = build_recording(spec)
            replayed = build_recording(replace(spec, trial_path=trial))
            self.assertEqual(saved.cue_mode, cues.SINE_GUARDED)
            self.assertEqual(saved.times, replayed.times)
            np.testing.assert_array_equal([f.muscle_lengths_mm for f in saved.frames],
                                          [f.muscle_lengths_mm for f in replayed.frames])
            np.testing.assert_allclose([f.processed_axes for f in saved.frames],
                                       [f.processed_axes for f in replayed.frames], atol=1.e-12, rtol=0.)
            sender = ReplayTwinOutput(VisualizerSettings(True), sender_factory=MemorySender)
            self.addCleanup(sender.close)
            index = len(saved.frames)//2
            self.assertTrue(sender.send_frame(saved, index, force=True))
            self.assertTrue(sender.send_frame(replayed, index, force=True))
            a, b = sender._sender.packets
            self.assertEqual(a['transform'], b['transform'])
            self.assertEqual(a['muscle_length_mm'], b['muscle_length_mm'])
            self.assertEqual(a['command_pressure_mbar'], (0.,)*6)
            self.assertEqual(guard.attempts, 0)


if __name__ == '__main__':
    unittest.main()
