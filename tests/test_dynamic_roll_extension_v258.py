# test_dynamic_roll_extension_v258.py ver 1
"""Ground-Loading roll opt-in and unchanged guards; standard-library unittest.

Synthetic fixtures, temporary catalogues and null output only. Run with
python -m unittest tests.test_dynamic_roll_extension_v258 -v
"""
from copy import deepcopy
from dataclasses import replace
import ast
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from core.dynamic_import import import_candidate
from core.dynamic_profiles import DynamicDeployment
from core.dynamic_qualification import QualificationError, platform_geometry_envelope
from core.motion_convention import MOTION_CONVENTION
from core.platform_geometry import geometry_id_for_platform
from core.telemetry_config import TelemetryConfig
from sims.nolimits2 import ride_config
from sims.nolimits2.variant_store import VariantStore
from tools.analyze_nl2_csv import make_backend, lengths_for_real
from tools.nl2_dynamic_profiles.package import prepare_bundle
from tools.nl2_sync.profile import (
    DynamicProfile, SCHEMA, EXTENDED_SCHEMA, GROUND_LOADING_ROLL_6X_POLICY,
    digest_json, multiplier_limits,
)

ROOT = Path(__file__).resolve().parents[1]


def policy_profile(*, extended=False, platform='platform_v2', gains=None, fallback=None):
    identity = dict(park='mdxlogo', platform=platform,
                    reference_sha256='a'*64, processing_sha256='b'*64)
    metadata = {'name': 'legacy_fixture'}
    if extended:
        metadata['gain_policy'] = GROUND_LOADING_ROLL_6X_POLICY
    return DynamicProfile([0., 1.], [[1.]*6, [2.]*6] if gains is None else gains,
                          [1.]*6 if fallback is None else fallback, identity, metadata)


def runtime_fixture(directory, park):
    """Minimal synthetic qualification, explicitly not evidence for real rides."""
    from tools.nl2_sync.matcher import Settings
    root = directory/'checkout'; root.mkdir()
    source = directory/'candidate'; source.mkdir()
    globals_snapshot = TelemetryConfig(ROOT/'sims/nolimits2/telemetry_config.ini').snapshot()
    variant = dict(label=ride_config.PARKS[park]['name'], park=park)
    base = ride_config.resolve_variant(variant); base['platform_key'] = 'platform_v2'
    coordinates = dict(transform_convention=MOTION_CONVENTION,
                       geometry_id=geometry_id_for_platform('platform_v2'))
    context = dict(platform='platform_v2', base_variant=base, telemetry=globals_snapshot,
                   tick_s=.05, intensity_percent=100., matcher=vars(Settings()), source_hashes={}, **coordinates)
    times = np.linspace(0., 1., 21)
    np.savez(source/'reference.npz', time_s=times,
             xyz_m=np.column_stack((times, np.zeros((21, 2)))),
             quaternion_xyzw=np.tile([0., 0., 0., 1.], (21, 1)), speed_mps=np.ones(21))
    identity = dict(park=park, platform='platform_v2',
        reference_sha256=hashlib.sha256((source/'reference.npz').read_bytes()).hexdigest(),
        processing_sha256=digest_json(context), park_sha256='a'*64,
        nl2_version='2.6.8.1', view_identity=[0, 0, 0, 0, 1], departure_station=[0, 0], **coordinates)
    metadata = dict(name='Synthetic roll6 test', target='strict', reference_file='reference.npz',
        processing=context, gain_policy=GROUND_LOADING_ROLL_6X_POLICY,
        validation=dict(nominal_qualified=True, heldout_pass=True, production_parity=True,
                        fallback_all_captures_pass=True), qualification='nominal_all_captures_pass')
    profile = DynamicProfile([0., 1.], [[1., 1., 1., 6., 1., .25]]*2,
                             [1., 1., 1., .8, 1., 1.], identity, metadata)
    profile.save(source/'profile.json')
    geometry = platform_geometry_envelope('platform_v2')
    def evidence(capture, role=None):
        row = dict(capture=capture, qualified=True, floor_violation_ticks=0,
            output_range_violation_ticks=0, nonfinite_ticks=0,
            minimum_output_length_mm=geometry['low']+12., maximum_output_length_mm=geometry['high']-12.,
            maximum_requested_excess_mm=0., allowance_mm=0., max_output_step_mm=20.,
            floor_required_mm=15.5, minimum_requested_floor_mm=100.)
        if role:
            row.update(role=role, production_parity=True, sync_lost_ticks=0)
        return row
    validation = dict(nominal=[evidence('trial1', 'fit'), evidence('trial2', 'heldout')],
        static_fallback=[evidence('trial1'), evidence('trial2')],
        note='Synthetic deterministic unit-test evidence only')
    (source/'validation.json').write_text(json.dumps(validation))
    catalog = directory/'catalog'
    VariantStore.create('platform_v2', dict(schema_version=1, platform_key='platform_v2',
                                          variants=[variant]), directory=catalog)
    return root, source, catalog, globals_snapshot, profile


class RollPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        isolated = patch.dict(os.environ, {'POC_RIDE_VARIANTS_DIR': str(self.directory/'isolated')})
        isolated.start(); self.addCleanup(isolated.stop)

    def test_legacy_keeps_v257_serialization_and_limit(self):
        p = policy_profile()
        self.assertEqual(p.to_dict()['schema'], SCHEMA)
        # Captured from the unmodified v257 serializer for this exact fixture.
        self.assertEqual(p.to_dict()['content_sha256'],
                         'e3638c1560144ffd509897fcf0131f62cc65e79060010186606f985ca591eaa3')
        path = self.directory/'legacy.json'; p.save(path)
        self.assertEqual(DynamicProfile.load(path).to_dict(), p.to_dict())
        with self.assertRaisesRegex(ValueError, 'gain limits'):
            policy_profile(gains=[[1., 1., 1., 2.01, 1., 1.]]*2)

    def test_extended_roundtrip_and_interpolation(self):
        gains = [[1., 1., 1., 2., 1., 2.], [1., 1., 1., 6., 1., 0.]]
        p = policy_profile(extended=True, gains=gains)
        self.assertEqual(p.gain_limits, (2., 2., 2., 6., 2., 2.))
        self.assertEqual(p.to_dict()['schema'], EXTENDED_SCHEMA)
        path = self.directory/'extended.json'; p.save(path)
        restored = DynamicProfile.load(path)
        self.assertEqual(restored.to_dict(), p.to_dict())
        np.testing.assert_allclose(restored.lookup(.5), (1., 1., 1., 4., 1., 1.))
        values = restored.lookup_many(np.linspace(0., 1., 101))
        self.assertTrue(np.all((values >= 0.) & (values <= restored.gain_limits)))
        self.assertFalse(restored.gains.flags.writeable)

    def test_each_axis_bound_and_all_fallback_bounds(self):
        for axis in range(6):
            with self.subTest(axis=axis):
                gains = np.ones((2, 6)); gains[:, axis] = (6. if axis == 3 else 2.)+.001
                with self.assertRaisesRegex(ValueError, 'gain limits'):
                    policy_profile(extended=True, gains=gains)
                fallback = np.ones(6); fallback[axis] = 2.001
                with self.assertRaisesRegex(ValueError, 'Fallback multiplier range'):
                    policy_profile(extended=True, fallback=fallback)
        for value in (-.001, np.nan, np.inf):
            with self.subTest(value=value):
                gains = np.ones((2, 6)); gains[:, 3] = value
                with self.assertRaises(ValueError):
                    policy_profile(extended=True, gains=gains)

    def test_wrong_platform_and_unknown_policies(self):
        with self.assertRaisesRegex(ValueError, 'requires Ground-Loading'):
            policy_profile(extended=True, platform='chair_v3')
        p = policy_profile()
        for policy in (None, 'all_axes_6x', 6, {'roll': 6}):
            with self.subTest(policy=policy), self.assertRaisesRegex(ValueError, 'gain policy'):
                DynamicProfile(p.time, p.gains, p.fallback, p.identity, {'gain_policy': policy})

    def test_rechecksummed_schema_policy_mismatch_is_rejected(self):
        for extended in (False, True):
            data = policy_profile(extended=extended).to_dict()
            data['schema'] = SCHEMA if extended else EXTENDED_SCHEMA
            data.pop('content_sha256'); data['content_sha256'] = digest_json(data)
            path = self.directory/('mismatch'+str(extended)+'.json'); path.write_text(json.dumps(data))
            with self.subTest(extended=extended), self.assertRaisesRegex(ValueError, 'schema and explicit gain policy'):
                DynamicProfile.load(path)

    def test_real_candidate_import_runtime_and_unchanged_motion_guards(self):
        for park in ('mdxlogo', 'blackbird'):
            with self.subTest(park=park):
                directory = self.directory/park; directory.mkdir()
                root, source, catalog, globals_snapshot, profile = runtime_fixture(directory, park)
                title = ride_config.PARKS[park]['name']+' [Roll6 Test]'
                package, relative, summary = prepare_bundle(source, title,
                    export_dir=directory/'exports', token='aabbccdd0258')
                self.assertEqual(summary['status'], 'offline_qualified_not_physically_commissioned')
                label, imported = import_candidate(package, platform_key='platform_v2', root=root, catalog_dir=catalog)
                store = VariantStore.load('platform_v2', directory=catalog)
                self.assertEqual(store.entry(label)['status'], 'candidate')
                bundle = DynamicDeployment.load(label=label, relative=imported, platform='platform_v2', park=park,
                    live_variant=store.snapshot(label), global_settings=globals_snapshot, root=root)
                self.assertEqual(imported, relative)
                self.assertEqual(bundle.profile.gain_limits[3], 6.)
                runtime = bundle.new_runtime()
                for i in range(16):
                    t = i*.05
                    runtime.tick(SimpleNamespace(pos_x=t, pos_y=0., pos_z=0., quat_x=0., quat_y=0., quat_z=0., quat_w=1.,
                        speed=1., frame=i, received_at=100.+t, coaster_index=0, train=0, car=0, seat=0, view_mode=1), now=100.+t)
                np.testing.assert_allclose(runtime.current_gains, (1., 1., 1., 6., 1., .25))
                request = runtime.multiply((1., 1., -1., 1., 1., 1.))
                self.assertAlmostEqual(request[3], 6.)
                backend = make_backend('platform_v2')
                physical = backend.real_with_ride_neutral_offset(backend.k.norm_to_real(request))
                self.assertAlmostEqual(physical[3], math.radians(8.))
                limited, _ = backend._limit_workspace(physical)
                lengths = lengths_for_real(backend, limited)
                self.assertGreaterEqual(min(lengths), backend.cfg.MUSCLE_MIN_LENGTH-1.e-7)
                self.assertLessEqual(max(lengths), backend.cfg.MUSCLE_MAX_LENGTH+1.e-7)
                self.assertGreaterEqual(backend._floor_clearance_for_real_transform(limited), 15.5-1.e-7)
                self.assertTrue(backend.workspace_limited)
                runtime.latch('test fallback transition')
                self.assertAlmostEqual(runtime.current_gains[3], 6.)
                for i in range(16, 25):
                    runtime.tick(None, now=100.+i*.05)
                np.testing.assert_allclose(runtime.current_gains, profile.fallback)
                # The capability does not replace held-out qualification.
                evidence = json.loads((source/'validation.json').read_text())
                evidence['nominal'][1]['qualified'] = False
                (source/'validation.json').write_text(json.dumps(evidence))
                before = (catalog/'platform_v2.json').read_bytes()
                with self.assertRaisesRegex(QualificationError, 'validation failed'):
                    prepare_bundle(source, title, export_dir=directory/'exports', token='aabbccdd0259')
                self.assertEqual((catalog/'platform_v2.json').read_bytes(), before)

    def test_saved_and_raw_analyzer_accept_roll6_and_keep_diagnostic_bounds(self):
        from tools.nl2_dynamic_profiles.replay import prepare, processing_identity
        from tools.nl2_dynamic_profiles.evaluate import calculate, diagnostic_rows
        from tools.nl2_sync.matcher import Reference
        from tools.nl2_sync_benchmark.pipeline import NoNetwork
        from tools.nl2_timing_study.analysis import read_trial
        from tools.nl2_timing_study.common import SCHEMA as TIMING_SCHEMA, sha256, write_json, write_table
        from tools.sim_player.dynamic_optimization import Geometry
        from tools.sim_player.dynamic_review import ReviewSpec, build_recording, profile_choice, read_diagnostics
        raw = self.directory/'synthetic_timing.csv'; trial = self.directory/'synthetic_trial.json'
        rows = []
        for i, phase in enumerate(np.arange(0., 4.0001, .05)):
            t = 2.25+phase; angle = .04*math.sin(phase)
            rows.append(dict(elapsed_s=t, receive_monotonic_s=100.+t, process_monotonic_s=100.+t+.01,
                send_monotonic_s=100.+t-.002, send_end_monotonic_s=100.+t-.0018, rtt_ms=2., queue_delay_ms=10.,
                phase='riding', state=3, frame=i*3, coaster_index=0, train=0, car=0, seat=0, view_mode=1,
                speed=5., pos_x=5.*phase, pos_y=0., pos_z=0., quat_x=0., quat_y=0.,
                quat_z=math.sin(angle/2), quat_w=math.cos(angle/2), g_force_x=0., g_force_y=1., g_force_z=0.,
                is_duplicate_frame=0, request_id=i))
        write_table(raw, rows)
        meta = dict(schema=TIMING_SCHEMA, status='complete', started_utc='synthetic', finished_utc='synthetic',
            ride='Blackbird', park_key='blackbird', repeat=1, warmup=False, machine={'label':'synthetic'},
            conditions='synthetic unit test only', park_sha256='a'*64, nl2_version='2.6.8.1',
            view_identity=[0, 0, 0, 0, 1], departure_station=[0, 0], epoch_monotonic_s=100.,
            marks=dict(dispatch_tx=2., first_motion=2.25, view_train_departed=2.75, view_train_returned=6.25),
            files={'timing':raw.name}, file_sha256={'timing':sha256(raw)}, quality_issues=[])
        write_json(trial, meta); trace = read_trial(trial); reference = Reference.from_trace(trace)
        folder = self.directory/'review'; folder.mkdir()
        np.savez_compressed(folder/'reference.npz', time_s=reference.time, xyz_m=reference.xyz,
                            quaternion_xyzw=reference.quat, speed_mps=reference.speed)
        with NoNetwork() as guard:
            series = prepare(ROOT, trace, trace, 'platform_v2', 'sine')
            identity, context = processing_identity(ROOT, series, 'platform_v2', 0., sha256(folder/'reference.npz'))
            gains = np.full((3, 6), .5); gains[:, 3] = [3., 6., 3.]
            profile = DynamicProfile([0., 2., 4.], gains, [.1]*6, identity,
                dict(name='Synthetic roll6 review', target='strict', reference_file='reference.npz',
                     processing=context, qualification='synthetic_only', gain_policy=GROUND_LOADING_ROLL_6X_POLICY,
                     source_captures=[dict(trial=trace.name, timing_sha256=sha256(raw))]))
            profile.save(folder/'profile.json')
            data = calculate(series, Geometry('platform_v2', 0.), profile)
            diagnostic = folder/(trace.name+'_dynamic_diagnostics.csv')
            write_table(diagnostic, list(diagnostic_rows(data, series)))
            self.assertEqual(profile_choice(folder/'profile.json').platform, 'platform_v2')
            spec = ReviewSpec(folder/'profile.json', trace.name)
            saved = build_recording(spec)
            replayed = build_recording(replace(spec, trial_path=trial))
            self.assertEqual(saved.times, replayed.times)
            self.assertGreater(max(f.analysis['dynamic']['multipliers'][3] for f in saved.frames), 5.9)
            np.testing.assert_array_equal([f.muscle_lengths_mm for f in saved.frames],
                                          [f.muscle_lengths_mm for f in replayed.frames])
            np.testing.assert_allclose([f.processed_axes for f in saved.frames],
                                       [f.processed_axes for f in replayed.frames])
            self.assertEqual(guard.attempts, 0)
        with diagnostic.open() as stream:
            good_rows = list(csv.DictReader(stream))
        for axis, value in (('surge', 2.001), ('roll', 6.001), ('yaw', 2.001)):
            invalid = deepcopy(good_rows); invalid[20]['multiplier_'+axis] = str(value)
            path = self.directory/('invalid_'+axis+'.csv'); write_table(path, invalid)
            with self.subTest(axis=axis), self.assertRaisesRegex(ValueError, 'per-axis gain limits'):
                read_diagnostics(path, profile)

    def test_gain_plot_uses_common_axis_ranges_for_ab_comparison(self):
        legacy = policy_profile()
        extended = policy_profile(extended=True, gains=[[1., 1., 1., 6., 1., .5]]*2)
        def record(profile):
            return SimpleNamespace(dynamic_profile={'profile':profile.to_dict()},
                frames=[SimpleNamespace(analysis={'dynamic':{'multipliers':profile.lookup(.5)}})])
        path = ROOT/'tools/sim_player/dynamic_panel.py'
        tree = ast.parse(path.read_text())
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'GainPlot')
        method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == 'set_recording')
        namespace = dict(np=np, multiplier_limits=multiplier_limits)
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), str(path), 'exec'), namespace)
        plot = SimpleNamespace(update=lambda:None)
        namespace['set_recording'](plot, record(legacy), record(extended))
        np.testing.assert_array_equal(plot.gain_limits, (2., 2., 2., 6., 2., 2.))
        self.assertEqual(plot.other[0, 3], 6.)
        namespace['set_recording'](plot, record(legacy))
        np.testing.assert_array_equal(plot.gain_limits, (2.,)*6)

    def test_diagnostic_gain_roundoff_is_accepted_but_overflow_is_rejected(self):
        from tools.nl2_sync.profile import AXES
        from tools.nl2_timing_study.common import write_table
        from tools.sim_player.dynamic_review import read_diagnostics, DIAGNOSTIC_GAIN_TOLERANCE
        profile = policy_profile(extended=True, gains=[[1., 1., 1., 6., 1., 1.]]*2)
        def diagnostic(value, filename):
            rows = []
            for t in (0., .05):
                row = dict(ride_elapsed_s=t, profile_phase_s=t, match_status='xyz',
                           applied=1, workspace_limited=0, final_clip=0)
                for axis in AXES:
                    gain = value if axis == 'roll' else 1.
                    row['multiplier_'+axis] = gain
                    row['post_washout_'+axis] = .01
                    row['requested_normalized_'+axis] = .01*gain
                for muscle in range(1, 7):
                    row[f'requested_muscle_{muscle}_mm'] = 850.
                    row[f'output_muscle_{muscle}_mm'] = 850.
                rows.append(row)
            path = self.directory/filename; write_table(path, rows)
            return path
        one_ulp = np.nextafter(6., np.inf)
        restored = read_diagnostics(diagnostic(one_ulp, 'roundoff.csv'), profile)
        self.assertEqual(restored.gains[0, 3], one_ulp)
        with self.assertRaisesRegex(ValueError, 'per-axis gain limits'):
            read_diagnostics(diagnostic(6.+2*DIAGNOSTIC_GAIN_TOLERANCE, 'overflow.csv'), profile)


if __name__ == '__main__':
    unittest.main()
