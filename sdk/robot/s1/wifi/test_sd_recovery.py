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
        for safe in (True, False):
            with patch('os.path.isfile', return_value=True), patch('subprocess.Popen') as launch:
                ns = dict(os=os, traceback=traceback, logger=Mock())
                exec(provision.HOOK.replace(b'if s1_safe_boot():', b'if safe():'), dict(ns, safe=lambda: safe))
                self.assertEqual(launch.call_count, int(not safe))

    def test_service_policy(self):
        sdk = provision.SDK
        self.assertEqual(provision.digest((sdk/'sdk.sh').read_bytes()), provision.SCRIPT)
        for f in (sdk/'sdk.sh', sdk/'wifi/hardware.hpp', sdk.parents[1]/'tools/sdk.sh',
                  sdk.parents[1]/'tools/s1-camera.sh', sdk.parents[1]/'tools/s1-mic-test'):
            self.assertNotRegex(f.read_text(), r'ctl\.stop|/system/bin/stop|stop dji_')

    def test_offline_recovery(self):
        from card import update
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(update(root, 'restore-check'))
            self.assertTrue(update(root, 'restore'))
            self.assertTrue(update(root, 'pause'))
            self.assertTrue(update(root, 'restore-check'))
            self.assertFalse(update(root, 'resume'))
            file = root/'S1SAFE.TXT'
            file.write_bytes(b'keep')
            with self.assertRaises(ValueError):
                update(root, 'resume')
            self.assertEqual(file.read_bytes(), b'keep')

    def test_no_adbd_boot_dependency(self):
        for name in ('sdk.sh', 'wifi/hardware.hpp'):
            self.assertNotIn('adbd', (provision.SDK/name).read_text())
