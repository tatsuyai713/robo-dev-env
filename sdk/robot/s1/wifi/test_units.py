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
    def test_direct_clears_old_desktop_environment(self):
        import units
        with patch.dict(os.environ, ROS_DOMAIN_ID='42', ZENOH_CONNECT='tcp/127.0.0.1:7448'), \
             patch.object(units, 'peer_config', return_value='mode="peer"'), \
             patch.object(units, 'namespace', return_value='/s1_test'):
            units.direct('test')
            self.assertNotIn('ROS_DOMAIN_ID', os.environ)
            self.assertNotIn('ZENOH_CONNECT', os.environ)
            self.assertEqual(os.environ['ZENOH_CONFIG_OVERRIDE'], 'mode="peer"')

    def test_discovery_during_setup_is_read_only(self):
        import fcntl, units
        with tempfile.TemporaryDirectory() as tmp, patch.object(units, 'ROOT', Path(tmp)):
            root = Path(tmp)
            key = b'x'*32
            pair = root/unit_id(key)
            pair.mkdir()
            (pair/'key').write_bytes(key)
            (pair/'address').write_text('192.168.1.5')
            (pair/'serial').write_text('3JKDH2T0011000')
            with (pair/'lock').open('w') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertEqual(units.peer_ids(), [])
                self.assertNotIn('192.168.1.5', units.peer_config())
                self.assertTrue(pair.exists())
                self.assertFalse((root/'devices.txt').exists())
            inventory(root)
            self.assertIn('tcp/192.168.1.5:17677', units.peer_config())

    def test_snapshot_skips_unavailable_peers(self):
        import socket, units
        with socket.socket() as online, socket.socket() as unavailable:
            online.bind(('127.0.0.1', 0))
            online.listen()
            unavailable.bind(('127.0.0.1', 0))
            peers = ['tcp/127.0.0.1:%d' % s.getsockname()[1] for s in (online, unavailable)]
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors):
                self.assertEqual(units.reachable_endpoints(peers), peers[:1])
            self.assertEqual(errors.getvalue(), '')

    def test_same_adb_serial(self):
        mask = os.umask(0o077)
        self.addCleanup(os.umask,mask)
        import test_provision as fixtures
        self.enterContext(patch.multiple(provision, STOCK=fixtures.STOCK, PROFILE=provision.digest(fixtures.PROFILE_STUB)))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        binary = root/'s1_wifi'
        binary.write_bytes(bytes.fromhex('7f454c460101'+'00'*12+'2800'))
        self.enterContext(patch.object(provision,'BINARY',binary))
        self.enterContext(patch.object(provision,'PAIRS',root/'s1-pair'))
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
        self.assertEqual((reg/'3JKDH2T0011000'/'serial').read_text().strip(),
                         '3JKDH2T0011000')
        units = inventory(reg)
        self.assertEqual(len(units),2)
        with self.assertRaises(ValueError):
            select(units)
        with self.assertRaises(ValueError):
            select(units,a.serial)
        self.assertEqual(select(units,first),first)
        run(a,'restore')
        with self.assertRaisesRegex(SystemExit, '再起動してから ADB を有効'):
            run(a)
        self.assertFalse(a.path(provision.KEY).exists())
        run(b)  # Same ADB serial, different robot.
        a.boot_id = '00000000-0000-4000-8000-000000000001'
        self.assertEqual(select(inventory(reg)),'3JKDH2T0011000')
        self.assertTrue(list((reg/first).glob('setup-*/manifest.json')))
        run(a)
        self.assertNotIn(first, inventory(reg))
        run(b)
        run(b, 'restore')
        with self.assertRaisesRegex(SystemExit, '再起動してから ADB を有効'):
            run(b)
        b.boot_id = '00000000-0000-4000-8000-000000000002'
        run(b)
        self.assertIn('3JKDH2T0011000', inventory(reg))

    def test_unpaired_device_gets_no_identity(self):
        mask = os.umask(0o077)
        self.addCleanup(os.umask,mask)
        import test_provision as fixtures
        self.enterContext(patch.multiple(provision, STOCK=fixtures.STOCK, PROFILE=provision.digest(fixtures.PROFILE_STUB)))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(provision,'PAIRS',root/'s1-pair'))
        reg = root/'s1-pair'
        device = Fake(root/'device',False)
        def run(action):
            with patch.object(provision,'USB',return_value=device), patch.object(
                    sys,'argv',['provision',action,'auto']),contextlib.redirect_stdout(io.StringIO()) as output:
                provision.main()
                return output.getvalue()
        result = run('restore')
        self.assertIn('復元済みです', result)
        self.assertNotIn('電源を一度切り', result)
        self.assertFalse(device.booted)
        self.assertFalse((reg/'unpaired-local_sim').exists())
        with patch.object(device, 'shell', side_effect=lambda c: device.boot_id if c.endswith('boot_id') else 'stopped' if c.endswith('dji_camera') else '' if c.startswith('ps |') else 'running'):
            with self.assertRaisesRegex(SystemExit, 'dji_camera'):
                run('restore')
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
        self.assertEqual(self.cli('resolve', a).strip(), sn)
        self.assertEqual(set(self.cli('list', '--ids').split()), {sn,b})
        self.cli('select', b)
        with patch.dict(os.environ, S1_ID=sn):
            self.assertEqual(self.cli('resolve').strip(), sn)
        self.cli('select', sn.lower())
        self.assertEqual(self.cli('resolve').strip(), sn)
        self.assertEqual((self.root/sn/receipt.name).read_text(), 'previous')
        self.assertFalse((self.root/a).exists())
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

    def test_wifi_power_commands(self):
        with patch('projects.connection') as connect, patch('provision.USB') as usb:
            agent = connect.return_value.__enter__.return_value
            agent.request.return_value = 'ACCEPTED'
            for action in ('reboot','poweroff'):
                self.cli(action, self.ids[0])
                connect.assert_called_with(self.ids[0])
                agent.request.assert_called_with(action.upper())
            usb.assert_not_called()

    def test_explicit_power_commands(self):
        a, b = self.ids
        with patch('provision.USB') as usb, patch('subprocess.run'):
            device = usb.return_value
            device.adb = ['adb', '-s', 'fake']
            device.inspect.return_value = {provision.KEY: True}
            device.pull.return_value = (self.root/a/'key').read_bytes()
            with self.assertRaises(ValueError):
                self.cli('poweroff', b, '--usb')
            device.shell.assert_not_called()
            self.cli('reboot', a, '--usb')
            device.run.assert_called_once_with(device.adb + ['reboot'])
            self.cli('poweroff', a, '--usb')
            device.shell.assert_called_once_with('/system/bin/reboot -p')

    def test_power_after_restore(self):
        for uid in self.ids:
            (self.root/uid/'key').unlink()
        sn = 'TESTSERIAL0001'
        (self.root/'selected').write_text(sn)
        with patch('provision.USB') as usb, patch('subprocess.run'):
            device = usb.return_value
            device.adb = ['adb', '-s', 'fake']
            device.inspect.return_value = {}
            device.robot_serial.return_value = sn
            self.cli('reboot')
            device.run.assert_called_once_with(device.adb + ['reboot'])
            self.cli('poweroff', sn)
            device.shell.assert_called_once_with('/system/bin/reboot -p')
            with self.assertRaises(ValueError):
                self.cli('reboot', 'DIFFERENT123')
            device.inspect.return_value = {provision.KEY: True}
            with self.assertRaises(ValueError):
                self.cli('reboot')
            self.assertEqual(device.run.call_count, 1)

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

    def test_info_only_selected_robot(self):
        a,b = self.ids
        ns = self.module.namespace
        with patch.object(self.module, 'probe', side_effect=[ns(a)+'/app\n'+ns(b)+'/app','TLS paired']):
            result = self.cli('info',a)
            self.assertIn(ns(a)+'/app', result)
            self.assertNotIn(ns(b)+'/app', result)
