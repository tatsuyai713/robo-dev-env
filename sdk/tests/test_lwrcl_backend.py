import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'tools'))
import robot_config as cfg
import robot_cli


class Backend(unittest.TestCase):
    def test_selection(self):
        for robot, signal in [('s1', 'pose'), ('duck', 'odom')]:
            with self.subTest(robot=robot), tempfile.TemporaryDirectory() as tmp, patch.object(cfg, 'WORK', Path(tmp)):
                folder = Path(tmp)
                io = folder/'io.yaml'
                io.write_text((SDK/f'policy/{robot}_app/examples/goal/io.yaml').read_text())
                parser = argparse.ArgumentParser()
                parser.error = lambda message: self.fail(message)
                args = argparse.Namespace(sim=False, action='deploy', backend=None)
                def resolve():
                    return cfg.native_command(robot, folder, args, parser)
                self.assertIsNone(resolve())
                cfg.path(robot).parent.mkdir()
                cfg.path(robot).write_text(json.dumps({'lwrcl.backend': 'native'}))
                # S1: an io.yaml error without a usage dump (sys.exit); Microduck: parser.error.
                with self.assertRaisesRegex(SystemExit if robot == 's1' else AssertionError, 'relay'):
                    resolve()
                io.write_text(io.read_text()+'\nrelay:\n  zenoh_to_native: ['+signal+']\n')
                if robot == 's1':
                    # target (/rl/goal) cannot be relayed: a Native S1 build refuses an input that never arrives.
                    with self.assertRaisesRegex(SystemExit, 'target'):
                        resolve()
                    io.write_text(io.read_text()+'runtime:\n  ipc_group: goal\n')  # a group node may send it
                self.assertEqual(resolve()[-1], '--with-relay')
                args.backend = 'zenoh'
                self.assertIsNone(resolve())
                args.backend, args.sim = None, True
                self.assertIsNone(resolve())
                args.backend = 'native'
                with self.assertRaisesRegex(AssertionError, 'SIM'):
                    resolve()
                args.action = 'build'
                self.assertEqual(resolve()[-1], '--sim')
                if robot == 's1':
                    io.write_text(io.read_text()+'relay_auth: hmac-sha256\n')
                    args.sim, args.backend = False, 'zenoh'
                    with self.assertRaisesRegex(AssertionError, 'relay_auth'):
                        resolve()

    @patch('robot_cli.subprocess.run')
    def test_management(self, execute):
        api = robot_cli.Management(robot_cli.profile_for('s1'))
        execute.return_value = subprocess.CompletedProcess([], 0, 'sample active enabled pid=2 revision=4\n', '')
        self.assertEqual(api.request('version', 'sample')['revision'], 4)
        self.assertEqual(api.request('status', 'sample')['state'], 'active')
        execute.return_value.stdout = 'ActiveState=active\nrevision=release-88-99\n'
        self.assertEqual(api.request('version', 'sample')['revision'], 'release-88-99')
        execute.return_value.stdout = ''
        self.assertFalse(api.request('version', 'sample')['ok'])
        execute.return_value = subprocess.CompletedProcess([], 3, '', 'offline')
        self.assertEqual(api.request('stop', 'sample')['exit_code'], 3)

    def test_launcher_wire(self):
        with tempfile.TemporaryDirectory() as tmp:
            def request(op, payload=b''):
                header = dict(api_version=1, operation=op, name='sample')
                result = subprocess.run([SDK/'tools/robot_launcher.py', '--root', tmp, 'stdio'],
                                        input=json.dumps(header).encode()+b'\n'+payload, capture_output=True)
                if result.returncode:
                    raise ValueError(result.stderr)
                info = json.loads(result.stdout)
                self.assertEqual((info['api_version'], info['operation']), (1, op))
                return info['output']
            with self.assertRaises(ValueError):
                request('shutdown')
            # A foreground test program is needed since launcher checks early exits.
            source = Path(tmp)/'wait.c'
            source.write_text('#include <unistd.h>\nint main(void){for(;;)pause();}')
            subprocess.run(['cc', source, '-o', Path(tmp)/'wait'], check=True)
            data = (Path(tmp)/'wait').read_bytes()
            packet = json.dumps([['bin/sample', len(data)]]).encode()+b'\n'+data
            try:
                self.assertIn(' inactive ', request('deploy', packet))
                self.assertEqual(request('version'), 'revision=1')
                self.assertIn('inactive', request('stop'))
            finally:
                if (Path(tmp)/'sample/current').exists():
                    request('remove')
