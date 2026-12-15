import io
import unittest
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent))
import provision
from sd_recovery import s1_card_safe


class RecoveryTests(unittest.TestCase):
    def test_card_layouts(self):
        for layout in ('gpt', 'mbr', 'plain'):
            buf = bytearray(10*512)
            buf[510:512] = b'\x55\xaa'
            if layout == 'gpt':
                buf[450] = 0xee
                buf[512:520] = b'EFI PART'
                buf[584], buf[592], buf[596] = 2, 8, 128
                buf[1024], buf[1056] = 1, 4
            if layout == 'mbr':
                buf[450], buf[454] = 12, 4
            b = 0 if layout == 'plain' else 2048
            buf[b+82:b+90] = b'FAT32   '
            buf[b+12:b+15] = bytes([2, 1, 1])
            buf[b+16], buf[b+32], buf[b+36], buf[b+44] = 1, 6, 1, 2
            root = b+1024
            self.assertFalse(s1_card_safe(io.BytesIO(buf)))
            buf[root:root+11] = b'S1SAFE  TXT'
            self.assertTrue(s1_card_safe(io.BytesIO(buf)))
            buf[root+11] = 0x10
            self.assertFalse(s1_card_safe(io.BytesIO(buf)))
            buf[root:root+512] = bytes([0xe5])*512
            buf[b+520] = 3
            buf[root+512:root+523] = b'S1SAFE  TXT'
            self.assertTrue(s1_card_safe(io.BytesIO(buf)))
            buf[b+520] = 2
            with self.assertRaises(ValueError):
                s1_card_safe(io.BytesIO(buf))

    def test_hook(self):
        import os, traceback
        from unittest.mock import Mock
        import subprocess
        for safe, initial, final, failed in (
                (True, False, False, False), (False, True, True, False),
                (False, False, True, False), (False, False, False, False),
                (False, False, False, True)):
            events = []
            def ready():
                events.append('check')
                return final if 'enable' in events else initial
            def enable(argv, **kw):
                self.assertEqual(argv, ['/system/bin/sh','/system/bin/adb_en.sh'])
                self.assertTrue(kw['check'])
                events.append('enable')
                if failed:
                    raise subprocess.TimeoutExpired(argv, 6)
            with patch('os.path.isfile', return_value=True), patch('os.path.exists', return_value=False), \
                 patch('subprocess.run', side_effect=enable), patch('time.sleep'), \
                 patch('subprocess.Popen', side_effect=lambda *a, **kw: events.append('launch')):
                ns = dict(os=os, traceback=traceback, logger=Mock(), safe=lambda: safe, ready=ready)
                hook = provision.HOOK.replace(b'if s1_safe_boot():', b'if safe():').replace(b'if s1_adb_ready():', b'if ready():')
                exec(hook, ns)
            if safe:
                self.assertEqual(events, [])
            elif initial:
                self.assertEqual(events, ['check','launch'])
            elif final:
                self.assertEqual(events, ['check','enable','check','launch'])
            else:
                self.assertEqual(events.count('enable'), 1)
                self.assertNotIn('launch', events)

    def test_service_policy(self):
        sdk = provision.SDK
        for f in (sdk/'wifi/hardware.hpp',
                  sdk.parents[1]/'tools/s1-camera.sh', sdk.parents[1]/'tools/s1-mic-test'):
            self.assertNotRegex(f.read_text(), r'ctl\.stop|/system/bin/stop|stop dji_')

    def test_restore_cli(self):
        import subprocess
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            sdk = Path(tmp)
            command = sdk/'s1'
            command.write_bytes((Path(__file__).resolve().parents[3]/'s1').read_bytes())
            cli = sdk/'robot/s1/wifi/cli'
            cli.parent.mkdir(parents=True)
            cli.write_text('#!/bin/sh\necho "$@"\n')
            cli.chmod(0o700)
            args = ['bash', str(command), 'restore']
            for answer in ('', '\n', 'No\n', 'y\n', 'yes\n', 'YES\n', ' Yes\n', 'Yes \n'):
                result = subprocess.run(args, input=answer, text=True, capture_output=True)
                self.assertEqual(result.returncode, 1)
                self.assertFalse(result.stdout)
                self.assertIn('デフォルト No', result.stderr)
            result = subprocess.run(args, input='Yes\n', text=True, capture_output=True, check=True)
            self.assertEqual(result.stdout.strip(), 'restore')
            for value in ('--usb', '/media/card', 'unexpected'):
                result = subprocess.run(args+[value], capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)

    def test_adb_is_required_without_a_connected_pc(self):
        from unittest.mock import mock_open
        ns = {}
        exec(provision.ADB_CHECK, ns)
        for state, functions, expected in [(b'running', b'rndis,adb\n', True),
                (b'stopped', b'adb', False), (b'running', b'rndis,acm', False)]:
            with patch('subprocess.check_output', return_value=state), patch('builtins.open', mock_open(read_data=functions)):
                self.assertEqual(ns['s1_adb_ready'](), expected)
        with patch('subprocess.check_output', side_effect=OSError):
            self.assertFalse(ns['s1_adb_ready']())
