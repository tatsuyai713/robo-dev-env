import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[1]


class Robot(unittest.TestCase):
    def test_profiles(self):
        for key in ('s1', 'microduck', 'duck'):
            result = subprocess.check_output([SDK/'bin/robot', key, 'signals'])
            self.assertIn(b'inputs', result)
            result = subprocess.check_output([SDK/'bin/robot', key, 'workflow', 'smoke01', '--dry-run',
                                              '--engine', 'mujoco', '--until', 'train'])
            self.assertIn(b'train smoke01', result)
            self.assertNotIn(b'deploy', result)

    def test_linux_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def launch(*args):
                return subprocess.check_output([SDK/'tools/robot_launcher.py', '--root', root/'services',
                                                args[0], 'sample', *args[1:]], text=True)
            source = root/'sample.c'
            source.write_text('#include <unistd.h>\nint main(){write(1,"ready",5); for (;;) pause();}')
            subprocess.run(['cc', source, '-o', root/'sample'], check=True)
            try:
                self.assertIn(' inactive ', launch('deploy', root/'sample'))
                self.assertIn('revision=1', launch('version'))
                self.assertIn(' active ', launch('start'))
                self.assertIn('ready', launch('logs'))
                self.assertIn('inactive', launch('stop'))
                self.assertIn(' active ', launch('start'))
            finally:
                if (root/'services/sample/current').exists():
                    launch('remove')
