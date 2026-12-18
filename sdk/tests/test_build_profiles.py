"""Exercise profile resolution without invoking the build daemon or training."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'tools'))
import robot_cli
import robot_config


class Profiles(unittest.TestCase):
    def test_profiles_match_target_runtime(self):
        profiles = robot_cli.profiles()
        self.assertIs(profiles['duck'], profiles['microduck'])
        for key, target in [('duck', ['yocto']), ('s1', ['android', '--abi', 'armeabi-v7a'])]:
            profile = profiles[key]
            self.assertEqual(robot_cli.native_target(profile), target)
            self.assertEqual(robot_cli.native_target(profile, True), ['sil'])
            robot_cli.check_build(key, target[0], target[-1], 'native')
            robot_cli.check_build(key, profile['build']['relay'], '', 'relay')
        for key, target, abi, mode in [('s1', 'yocto', '', 'native'), ('duck', 's1-zenoh', '', 'relay'),
                                       ('s1', 'android', 'arm64-v8a', 'native'), ('s1', 'sil', '', 'relay')]:
            with self.assertRaises(ValueError):
                robot_cli.check_build(key, target, abi, mode)

    def test_invalid_profile_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'robot/test').mkdir(parents=True)
            (root/'robot/extra').mkdir()
            (root/'test').write_text('#!/bin/sh\n')
            (root/'test').chmod(0o755)
            (root/'catalog').write_text('test: {inputs: {}, outputs: {}}')
            p = robot_cli.profile_for('s1')
            p.update(name='test', adapter='test', model='test', signals={'group': 'test', 'catalog': 'catalog'})
            p['deployment']['command'] = ['test', 'project']
            (root/'robot/test/robot.yaml').write_text(yaml.safe_dump(p))
            p['name'] = 'extra'
            for override in [dict(aliases='test'), dict(namespace={'environment':'BAD', 'prefix':'/bad"'}),
                             dict(deployment=dict(p['deployment'], command=['../test'])), dict(signals=None), dict(build={}), dict(engines=[None]),
                             dict(limits={'max_parallel': True}), dict(parallel_by_engine={'other': 1})]:
                (root/'robot/extra/robot.yaml').write_text(yaml.safe_dump({**p, **override}))
                with self.subTest(override=override):
                    with self.assertRaisesRegex(ValueError, 'Invalid profile'):
                        robot_cli.profiles(root)
                    with redirect_stderr(io.StringIO()) as log:
                        self.assertEqual(list(robot_cli.profiles(root, skip_invalid=True)), ['test'])
                    self.assertIn('extra/robot.yaml', log.getvalue())

    def test_profile_deployment_argv(self):
        for key in ('duck', 's1'):
            profile = robot_cli.profile_for(key)
            self.assertEqual(robot_cli.Management(profile).command('deploy', 'go', '--sim'),
                             [str(SDK/key), 'project', 'deploy', 'go', '--sim'])
            profile['deployment']['command'] = [key, 'custom']
            self.assertEqual(robot_cli.Management(profile).command('stop', 'go'),
                             [str(SDK/key), 'custom', 'stop', 'go'])

    def test_parallel_boundaries(self):
        profiles = robot_cli.profiles()
        for key, engine, maximum in [('duck', 'surrogate', 8192), ('s1', 'planar', 1048576), ('s1', 'isaac', 4096)]:
            args = ['train', 'sample', '--engine='+engine]
            robot_cli.check_options(profiles[key], args+['--parallel', str(maximum)])
            for value in ['0', '-1', '', '3.2', str(maximum+1)]:
                with self.assertRaises(ValueError):
                    robot_cli.check_options(profiles[key], args+['--parallel='+value])
        with patch.object(robot_config, 'read', return_value={'train.engine': 'planar'}):
            robot_cli.check_options(profiles['s1'], ['train', 'sample', '--parallel=8192'])
        with patch.object(robot_config, 'read', return_value={'train.engine': 'mujoco'}):
            with self.assertRaisesRegex(ValueError, '4096'):
                robot_cli.check_options(profiles['s1'], ['train', 'sample', '--parallel=8192'])
