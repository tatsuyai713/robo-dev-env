"""Exercise S1 project management without connecting to a robot."""
import ast
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'tools'))
import s1_onboard as host
import s1_project_device as device


class Onboard(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bundle = self.root/'bundle'
        (self.bundle/'bin').mkdir(parents=True)
        (self.bundle/'lib').mkdir()
        self.binary = self.bundle/'bin/node'
        self.binary.write_bytes(b'node')
        self.projects = str(self.root/'projects')

    def test_usb_observation_requires_new_connection_on_paired_device(self):
        usb = Mock()
        ip = 'inet 192.168.42.2/24'
        old = '0: 022AA8C0:450D 012AA8C0:0001 01'
        new = '1: 022AA8C0:450D 012AA8C0:0002 01'
        with patch.dict(os.environ, S1_BENCH_OBSERVATION='auto'), patch.object(host.socket, 'create_connection'):
            usb.shell.side_effect = [ip, old, old, ip, old, old+'\n'+new]
            self.assertIsNone(host.observation_address(usb))
            self.assertEqual(host.observation_address(usb), '192.168.42.2')

    def test_usb_observation_fallback_and_override(self):
        usb = Mock()
        with patch.dict(os.environ, S1_BENCH_OBSERVATION='wifi'):
            self.assertIsNone(host.observation_address(usb))
            usb.shell.assert_not_called()
        usb.shell.return_value = ''
        with patch.dict(os.environ, S1_BENCH_OBSERVATION='usb'):
            with self.assertRaisesRegex(RuntimeError,'rndis0'):
                host.observation_address(usb)

    def test_usb_route_preserves_wifi_apps(self):
        pair = self.root/'S1TEST'
        pair.mkdir()
        (pair/'address').write_text('192.168.23.5')
        (pair/'app-ports.json').write_text('{"demo":18000}')
        with patch.object(host.units, 'ROOT', self.root):
            endpoints = host.units.robot_endpoints('S1TEST', 17678, observation_ip='192.168.42.2')
            self.assertEqual(endpoints, ['tcp/192.168.42.2:%d'%i for i in range(17674,17678)] +
                             ['tcp/192.168.23.5:17678','tcp/192.168.23.5:18000'])

    def deploy(self, name):
        return device.manage(self.projects, 'deploy', name, io.BytesIO(host.pack(self.bundle)))

    def test_reclaim_only_unlocked_private_segments(self):
        root = self.root/'shm'
        root.mkdir(mode=0o700)
        for name in ['100.zenoh','101.zenoh','unrelated','102.zenoh']:
            path=root/name
            path.touch(mode=0o600)
            if name!='102.zenoh':
                os.utime(path,(1,1))
        (root/'103.zenoh').symlink_to(root/'unrelated')
        with patch.object(device,'SHM_DIR',str(root)), patch.object(device,'UID',os.getuid()), \
             (root/'101.zenoh').open() as live:
            device.fcntl.flock(live,device.fcntl.LOCK_SH)
            device.reclaim_shm()
            self.assertEqual(sorted(p.name for p in root.iterdir()),
                             ['101.zenoh','102.zenoh','103.zenoh','unrelated'])

    def test_independent_publishers_and_app(self):
        base = str(self.root)
        (self.root/'unit-id').write_text('TEST12345678')
        (self.root/'work').mkdir()
        with patch.object(device, 'BASE', base), patch.object(device, 'prepare_shm'), \
             patch.object(device.os, 'getuid', return_value=device.UID), \
             patch.object(device.os, 'geteuid', return_value=device.UID), \
             patch.object(device.os, 'umask'), patch.object(device, 'wlan_address', return_value=None), \
             patch.object(device.subprocess, 'Popen') as launch, \
             patch.object(device.sys, 'argv', ['units.py','boot','all']), \
             patch.dict(os.environ, {'S1_PREVIEW_FD':'91'},clear=True):
            with patch.object(device.os,'close') as close:
                device.dispatch()
                close.assert_called_once_with(91)
            os.environ['S1_MIC_ONLY']='1'
            device.dispatch()
            self.assertEqual(launch.call_count,4)
            self.assertEqual({call.args[0][-1] for call in launch.call_args_list},set(device.PUBLISHERS))
            for call in launch.call_args_list:
                role = call.args[0][-1]
                env = call.kwargs['env']
                self.assertEqual(env['S1_NAMESPACE'],'/s1_TEST12345678')
                self.assertEqual(env['ZENOH_CONFIG_OVERRIDE'],device.publisher_config(role))
                self.assertEqual(call.kwargs['pass_fds'],(91,) if role=='s1_camera' else ())
                self.assertEqual('S1_PREVIEW_FD' in env,role=='s1_camera')
            _, env = device.launch_env(self.projects,[],None,requested=17999)
            for port in device.PUBLISHERS.values():
                self.assertIn('tcp/127.0.0.1:%d' % port,env['ZENOH_CONFIG_OVERRIDE'])
            self.assertIn('transport/shared_memory/enabled=true',env['ZENOH_CONFIG_OVERRIDE'])

    def test_boot_needs_only_preloaded_modules(self):
        # The launcher drops privileges first. Other stdlib modules cannot load then.
        source = Path(device.__file__).read_text()
        hook = Path(host.units.__file__).with_name('onboard.hpp').read_text()
        ready = set(hook.split('R"PY(import ')[1].splitlines()[0].split(', '))
        tree = ast.parse(source, feature_version=(3, 5))
        needed = {a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names}
        self.assertFalse(needed-ready)
        self.assertFalse([n for n in ast.walk(tree) if isinstance(n, ast.JoinedStr)])

    def test_check_and_logs(self):
        self.deploy('app')
        folder = self.root/'projects/app'
        def run(action, **kwargs):
            return device.service(self.projects,action,'app',**kwargs)
        self.assertIn('app SHA256 OK',run('check'))
        self.assertEqual(run('logs'),'')
        (folder/'app.log').write_bytes('一\n二\n'.encode()+b'bad \xff\n')
        self.assertEqual(run('logs',lines=2),'二\nbad \ufffd')
        for count in (0,501):
            with self.assertRaises(ValueError):
                run('logs',lines=count)
        (folder/'current/bin/node').write_bytes(b'edit')
        with self.assertRaisesRegex(ValueError,'mismatch: app bin/node'):
            run('check')
        self.deploy('app')
        (folder/'current/lib/extra.so').write_bytes(b'')
        with self.assertRaisesRegex(ValueError,'lib/extra.so'):
            run('check')
        (folder/'current'/device.HASHES).unlink()
        with self.assertRaisesRegex(ValueError,'older SDK'):
            run('check')
        for action in ('check','logs'):
            with self.assertRaisesRegex(ValueError,'Not installed'):
                device.service(self.projects,action,'missing')

    @patch.dict('os.environ', S1_APP_TRANSPORT='usb')
    def test_host_check_and_logs(self):
        from types import SimpleNamespace
        replies = []
        sent = []
        manager = Path(device.__file__).read_bytes()
        usb = SimpleNamespace(shell=lambda c: sent.append(c) or replies.pop(0), pull=lambda p: manager)
        @contextlib.contextmanager
        def stage(uid, payload, require_active=False):
            self.assertFalse(require_active)
            yield usb, 'helper'
        uid = 's1-'+'a'*12
        (self.root/uid).mkdir()
        def run(action, reply, **kwargs):
            replies.append(reply)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                host.dispatch(action,'app',None,uid,**kwargs)
            return out.getvalue(), err.getvalue()
        with patch.object(host,'staging',stage), patch.object(host.units,'ROOT',self.root):
            text = 'a\nS1_PORTS {}\n二'
            self.assertEqual(run('logs','S1_OK '+json.dumps(text)+'\r\nS1_PORTS {}',lines=7)[0],text+'\n')
            self.assertEqual(sent[-1],'helper logs app - 7')
            self.assertEqual(run('check','S1_OK app SHA256 OK\nS1_PORTS {}'),('app SHA256 OK\n',''))
            manager = b'old'
            self.assertIn('s1 setup',run('check','S1_OK app SHA256 OK\nS1_PORTS {}')[1])
            with self.assertRaisesRegex(RuntimeError,'^ValueError: No deployed SHA-256$'):
                run('check','Traceback (most recent call last):\n  File x\nValueError: No deployed SHA-256')

    def test_wifi_discovery(self):
        cfg = device.config(17679, [17678], '192.0.2.9')
        self.assertIn('scouting/multicast/enabled=true', cfg)
        self.assertIn('scouting/multicast/interface="192.0.2.9"', cfg)
        self.assertIn('tcp/192.0.2.9:17679', cfg)
        self.assertIn('tcp/127.0.0.1:17678', cfg)
        self.assertIn('tcp/127.0.0.1:17679', cfg)

    def test_boot_discovers_only_wlan_address(self):
        import socket
        reply = bytes(20)+socket.inet_aton('192.0.2.7')+bytes(16)
        with patch.object(device.fcntl,'ioctl',return_value=reply) as query:
            self.assertEqual(device.wlan_address(), '192.0.2.7')
            self.assertEqual(query.call_args.args[2].rstrip(b'\0'), b'wlan0')
            query.side_effect = OSError
            self.assertIsNone(device.wlan_address())

    @patch.dict('os.environ', S1_APP_TRANSPORT='usb')
    def test_verified_usb(self):
        self.enterContext(patch.object(host.units, 'ROOT', self.root))
        key = b'A'*32
        uid = host.units.unit_id(key)
        pair = self.root/uid
        pair.mkdir()
        (pair/'key').write_bytes(key)
        with patch.object(host.provision, 'USB') as usb, patch('subprocess.run'):
            robot = usb.return_value
            robot.inspect.return_value = {host.provision.KEY: [stat.S_IFREG,0,0,0o600,32],
                                          host.provision.BASE: [stat.S_IFDIR,0,0,0o711,0]}
            robot.pull.return_value = b'B'*32
            with self.assertRaises(ValueError):
                host.dispatch('deploy','app',self.bundle,uid)
            robot.install.assert_not_called()
            robot.pull.return_value = key
            robot.shell.return_value = 'S1_OK app deployed\r\nS1_PORTS {"app":17679,"other":17678}'
            host.dispatch('deploy','app',self.bundle,uid)
            robot.install.assert_any_call(host.provision.STAGE+'/bundle',host.pack(self.bundle),600)
            self.assertTrue(robot.shell.call_args.args[0].endswith(' deploy app'))
            (pair/'address').write_text('192.168.1.5')
            self.assertEqual(json.loads((pair/'app-ports.json').read_text()),{'app':17679,'other':17678})
            self.assertIn('tcp/192.168.1.5:17679', host.units.peer_config([uid]))
            robot.shell.return_value = 'S1_OK app stopped\nS1_PORTS {"other":17678}'
            host.dispatch('stop','app',None,uid)
            self.assertNotIn('tcp/192.168.1.5:17679', host.units.peer_config([uid]))
            self.assertIn('tcp/192.168.1.5:17678', host.units.peer_config([uid]))
            robot.shell.return_value = 'S1_OK other removed\nS1_PORTS {}'
            host.dispatch('remove','other',None,uid)
            self.assertEqual(json.loads((pair/'app-ports.json').read_text()),{})
            robot.shell.return_value = 'permission error'
            with self.assertRaises(RuntimeError):
                host.dispatch('start','app',None,uid)
            self.assertIn('rmdir',robot.checked.call_args.args[0])

    def test_bundle_chunk_boundaries(self):
        library = self.bundle/'lib/libtest.so'
        library.write_bytes(bytes(range(256))*257)
        self.binary.write_bytes(b'x'*65536)
        self.deploy('app')
        folder = self.root/'projects/app'
        for path in (self.binary, library):
            self.assertEqual((folder/'current'/path.relative_to(self.bundle)).read_bytes(), path.read_bytes())
        self.assertIn('SHA256 OK', device.check(str(folder), 'app'))

    def test_atomic_deploy(self):
        self.deploy('app')
        folder = self.root/'projects/app'
        current = folder/'current/bin/node'
        self.binary.write_bytes(b'new')
        with self.assertRaises(ValueError):
            device.deploy(str(folder),io.BytesIO(host.pack(self.bundle)[:-1]))
        self.assertEqual(current.read_bytes(), b'node')
        self.deploy('app')
        self.assertEqual(current.read_bytes(), b'new')
        (self.bundle/'lib/bad').symlink_to(self.binary)
        with self.assertRaises(ValueError):
            host.pack(self.bundle)
        (folder/'process').write_text(json.dumps([os.getpid(),'stale',17678]))
        with patch.object(os,'kill') as kill:
            device.manage(self.projects,'stop','app')
            kill.assert_not_called()

    @unittest.skipUnless(shutil.which('cc') and sys.platform.startswith('linux'), 'Linux C compiler')
    def test_independent_peers(self):
        subprocess.run(['cc','-x','c','-','-o',self.binary],check=True,text=True,input="""
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
int main(void) {
  puts(getenv("ZENOH_CONFIG_OVERRIDE")); fflush(stdout);
  for (;;) pause();
}
""")
        children = []
        spawn = subprocess.Popen
        def launch(*a, **kw):
            child = spawn(*a, **kw)
            children.append(child)
            return child
        def cleanup():
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait()
        self.addCleanup(cleanup)
        with patch.object(device.subprocess,'Popen',side_effect=launch):
            for name in ('first','second'):
                self.deploy(name)
                device.manage(self.projects,'start',name)
                self.assertEqual(os.getsid(children[-1].pid),children[-1].pid)
        second = (self.root/'projects/second/app.log').read_text()
        self.assertIn('listen/endpoints=["tcp/127.0.0.1:17679"]',second)
        self.assertIn('connect/endpoints=["tcp/127.0.0.1:17678"]',second)
        self.assertIn('scouting/multicast/enabled=false',second)
        self.assertIn('scouting/gossip/enabled=true',second)
        self.assertIn('scouting/gossip/autoconnect=[]',second)
        with self.assertRaises(RuntimeError):
            self.deploy('first')
        device.manage(self.projects,'stop','first')
        self.assertEqual(children[0].wait(timeout=1), -15)
        self.assertIsNone(children[1].poll())
        device.manage(self.projects,'stop','second')
    @unittest.skipUnless(shutil.which('cc') and sys.platform.startswith('linux'), 'Linux only')
    def test_systemd_lifecycle(self):
        subprocess.run(['cc','-x','c','-','-o',self.binary],check=True,text=True,input="""
#include <unistd.h>
int main(void) { for (;;) pause(); }
""")
        children = []
        popen = subprocess.Popen
        def launch(*a, **kw):
            child = popen(*a, **kw)
            children.append(child)
            return child
        def cleanup():
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait()
        self.addCleanup(cleanup)
        self.enterContext(patch.object(device.subprocess,'Popen',side_effect=launch))
        def cmd(action, name='one', now=False):
            payload = io.BytesIO(host.pack(self.bundle)) if action == 'deploy' else None
            return device.service(self.projects,action,name,payload,now=now)
        self.assertIn('one inactive disabled', cmd('deploy'))
        cmd('deploy','two')
        self.assertFalse(children)
        cmd('start')
        cmd('enable','two',now=True)
        self.assertIn('two active enabled',cmd('installed'))
        self.assertEqual(set(device.active_ports(self.projects)), {'one','two'})
        self.assertIn('one active disabled',cmd('disable'))
        self.assertIsNone(children[0].poll())
        self.assertIn('one inactive disabled',cmd('stop'))
        self.assertEqual(set(device.active_ports(self.projects)), {'two'})
        self.assertIn('one inactive enabled',cmd('enable'))
        cmd('boot')
        self.assertIn('one active enabled',cmd('status'))
        cmd('restart')
        cmd('deploy')
        self.assertIn('revision=2',cmd('status'))
        self.assertIsNone(children[1].poll())
        original = self.binary.read_bytes()
        self.binary.write_bytes(b'invalid-binary')
        self.assertIn('one inactive disabled',cmd('deploy'))
        with self.assertRaises(OSError):
            cmd('start')
        self.assertIn('one inactive disabled',cmd('status'))
        self.assertIn('revision=3',cmd('status'))
        self.binary.write_bytes(original)
        self.assertIn('one inactive disabled',cmd('disable',now=True))
        self.assertIn('one inactive disabled',cmd('deploy'))
        cmd('boot')
        self.assertIn('one inactive disabled',cmd('status'))
        cmd('enable',now=True)
        cmd('remove')
        self.assertFalse((self.root/'projects/one').exists())
        self.assertIn('two active enabled',cmd('installed'))
        cmd('shutdown')
