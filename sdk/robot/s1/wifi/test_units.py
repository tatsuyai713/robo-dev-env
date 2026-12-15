import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).parent))
import provision
import read_serial
import stat
from test_provision import Fake
from units import inventory, select, unit_id


class Units(unittest.TestCase):
    def test_same_adb_serial(self):
        mask = os.umask(0o077)
        self.addCleanup(os.umask,mask)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        binary = root/'s1_wifi'
        binary.write_bytes(bytes.fromhex('7f454c460101'+'00'*12+'2800'))
        self.enterContext(patch.object(provision,'BINARY',binary))
        self.enterContext(patch.object(provision,'ARTIFACTS',root))
        self.enterContext(patch.object(provision.time,'sleep'))
        reg = root/'s1-pair'
        def run(device, action='setup'):
            with patch.object(provision,'USB',return_value=device), patch.object(
                    sys,'argv',['provision',action,'auto']),contextlib.redirect_stdout(io.StringIO()):
                provision.main()
        a,b = Fake(root/'a',False),Fake(root/'b',False)
        run(a)
        first = select(inventory(reg))
        self.assertEqual(first, unit_id(a.pull(provision.KEY)))
        (reg/first).rename(reg/a.serial)
        self.assertEqual(select(inventory(reg)),first)
        run(a)
        b.robot_serial = lambda: '3JKDH2T0011000'
        run(b)
        self.assertEqual((reg/unit_id(b.pull(provision.KEY))/'serial').read_text().strip(),
                         '3JKDH2T0011000')
        units = inventory(reg)
        self.assertEqual(len(units),2)
        with self.assertRaises(ValueError):
            select(units)
        with self.assertRaises(ValueError):
            select(units,a.serial)
        self.assertEqual(select(units,first),first)
        run(a,'restore')
        self.assertEqual(select(inventory(reg)),unit_id(b.pull(provision.KEY)))
        self.assertTrue(list((reg/first).glob('setup-*/manifest.json')))
        run(a)
        self.assertNotIn(first, inventory(reg))

    def test_unpaired_device_gets_no_identity(self):
        mask = os.umask(0o077)
        self.addCleanup(os.umask,mask)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(provision,'ARTIFACTS',root))
        reg = root/'s1-pair'
        device = Fake(root/'device',False)
        def run(action):
            with patch.object(provision,'USB',return_value=device), patch.object(
                    sys,'argv',['provision',action,'auto']),contextlib.redirect_stdout(io.StringIO()):
                provision.main()
        for action in ('pause','resume'):
            with self.assertRaises(SystemExit):
                run(action)
        self.assertEqual([p.name for p in reg.iterdir() if p.is_dir()],[])
        run('restore-check')
        run('restore-check')
        run('restore')
        self.assertTrue(device.booted)
        self.assertEqual([p.name for p in reg.iterdir() if p.is_dir()],['unpaired-local_sim'])
        self.assertEqual(len(list((reg/'unpaired-local_sim').glob('restore-check-*/manifest.json'))),2)
        self.assertFalse(any((reg/'unpaired-local_sim'/name).exists() for name in ('key','address','versions.json')))
        self.assertEqual(inventory(reg),{})
        self.assertFalse(device.path(provision.KEY).exists())



class DeviceCommands(unittest.TestCase):
    def setUp(self):
        import units
        self.module = units
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(units, 'ROOT', self.root))
        self.enterContext(patch.dict(os.environ, S1_ID=''))
        self.addCleanup(os.umask, os.umask(0o077))
        self.ids = []
        for i in (1, 2):
            key = bytes([i])*32
            uid = unit_id(key)
            self.ids.append(uid)
            folder = self.root/uid
            folder.mkdir()
            (folder/'key').write_bytes(key)
            (folder/'address').write_text(f'192.0.2.{i}')

    def cli(self, *args):
        with patch.object(sys, 'argv', ['s1', *args]), contextlib.redirect_stdout(io.StringIO()) as out:
            self.module.main()
            return out.getvalue()

    def test_usb_refresh_preserves_selection_and_receipts(self):
        a, b = self.ids
        sn = '3JKDH2T0011000'
        self.cli('select', a)
        receipt = self.root/a/'deployed.sha256'
        receipt.write_text('previous')
        with patch('provision.USB') as usb, patch('subprocess.run'):
            device = usb.return_value
            device.inspect.return_value = {provision.KEY: [stat.S_IFREG, 0, 0, 0o600, 32]}
            device.pull.return_value = (self.root/a/'key').read_bytes()
            device.robot_serial.return_value = sn
            self.assertIn('* '+sn, self.cli('list', '--usb'))
            device.robot_serial.return_value = None
            with self.assertRaises(ValueError):
                self.cli('list','--usb')
            device.pull.return_value = (self.root/b/'key').read_bytes()
            device.robot_serial.return_value = sn
            with self.assertRaises(SystemExit):
                self.cli('list','--usb')
            self.assertFalse((self.root/b/'serial').exists())
        self.assertEqual(self.cli('id').strip(), sn)
        self.assertEqual(self.cli('resolve', a).strip(), a)
        self.assertEqual(set(self.cli('list', '--ids').split()), {sn,b})
        self.cli('select', b)
        with patch.dict(os.environ, S1_ID=sn):
            self.assertEqual(self.cli('resolve').strip(), a)
        self.cli('select', sn.lower())
        self.assertEqual(self.cli('resolve').strip(), a)
        self.assertEqual(receipt.read_text(), 'previous')
        with patch.object(self.module, 'probe', return_value=None):
            self.assertIn(sn+' (selected)', self.cli('info',sn))

    def test_serial_protocol(self):
        seq = 0x1234
        self.assertEqual(read_serial.request(seq).hex(), '550e0466c9283412400051015e56')
        frame = bytes.fromhex('551e048a28c93412800051000e00334a4b4448325430303131303030d22d')
        self.assertEqual(read_serial.decode(frame, seq), '3JKDH2T0011000')
        with patch.object(read_serial.socket, 'socket') as sock, \
                patch.object(read_serial.time, 'time', return_value=seq/1000):
            client = sock.return_value.__enter__.return_value
            client.sendto.side_effect = [FileNotFoundError(), 14]
            client.recv.side_effect = [frame[:-1], frame]
            self.assertEqual(read_serial.read(), '3JKDH2T0011000')
            client.sendto.assert_called_with(read_serial.request(seq), '\x00/duss/mb/0x900')
        self.assertIsNone(read_serial.decode(frame, seq+1))
        self.assertIsNone(read_serial.decode(frame[:-1], seq))
        self.assertIsNone(read_serial.decode(frame[:-1]+bytes(1), seq))
        for i in (4,5,8,9,10,11,12,13,14):
            bad = bytearray(frame)
            bad[i] ^= 0x80
            bad[-2:] = read_serial.crc(bad[:-2], 0x3692, 0x8408).to_bytes(2,'little')
            self.assertIsNone(read_serial.decode(bad, seq), i)

    def test_shell_verifies_selected_usb(self):
        a, b = self.ids
        self.cli('select', a)
        with patch('provision.USB') as usb, patch('subprocess.run') as run, \
                patch.object(sys.stdin, 'isatty', return_value=True), \
                patch.object(sys.stdout, 'isatty', return_value=True):
            device = usb.return_value
            device.adb = ['adb', '-s', 'same-serial']
            device.inspect.return_value = {provision.KEY: True}
            device.pull.return_value = (self.root/b/'key').read_bytes()
            run.return_value.returncode = 0
            with self.assertRaises(ValueError):
                self.module.device_shell(a)
            self.assertEqual(run.call_count, 1)
            self.module.device_shell(b)
            self.assertEqual(run.call_args.args[0][1:], ['exec', 's1-adb', *device.adb, 'shell'])
        self.assertEqual(self.cli('id').strip(), a)

    def test_persistent_target(self):
        a, b = self.ids
        with self.assertRaises(ValueError):
            self.cli('id')
        self.cli('select', a)
        self.assertIn('* '+a, self.cli('list'))
        self.assertEqual(set(self.cli('list', '--ids').split()), set(self.ids))
        with patch.object(self.module, 'probe', return_value=None):
            self.assertIn('192.0.2.2', self.cli('info', b))
            self.assertIn('192.0.2.1', self.cli('info'))
        with self.assertRaises(ValueError):
            self.cli('select', 'unregistered')
        self.assertEqual(a, self.cli('id').strip())
        self.cli('select', b)
        self.assertEqual(b, self.cli('id').strip())
        (self.root/b/'address').unlink()
        with self.assertRaises(ValueError):
            self.cli('id')

    def test_live_graph_and_stale_session(self):
        a, b = self.ids
        with patch.object(self.module, 'probe', return_value='/sim/driver\n/driver\n/app') as probe:
            with self.module.live_session(a, True):
                result = self.cli('info', a)
                self.assertIn('bridge (2)', result)
                self.assertNotIn('/sim/', result)
                self.assertIn('/app', result)
                self.assertIn('ROS_DOMAIN_ID', probe.call_args.kwargs)
                self.assertIsNone(self.module.session(b))
            self.assertIsNone(self.module.session(a))


if __name__=='__main__':
    unittest.main()
