"""Exercise S1 project management without connecting to a robot."""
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
from unittest.mock import patch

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

    def deploy(self, name):
        return device.manage(self.projects, 'deploy', name, io.BytesIO(host.pack(self.bundle)))

    def test_wifi_discovery(self):
        cfg = device.config(17679, [17678], '192.0.2.9')
        self.assertIn('scouting/multicast/enabled=true', cfg)
        self.assertIn('scouting/multicast/interface="192.0.2.9"', cfg)
        self.assertIn('tcp/192.0.2.9:17679', cfg)
        self.assertIn('tcp/127.0.0.1:17678', cfg)
        self.assertIn('tcp/127.0.0.1:17679', cfg)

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
            robot.shell.return_value = 'S1_OK app deployed'
            host.dispatch('deploy','app',self.bundle,uid)
            robot.install.assert_any_call(host.provision.STAGE+'/bundle',host.pack(self.bundle),600)
            self.assertTrue(robot.shell.call_args.args[0].endswith(' deploy app'))
            robot.shell.return_value = 'permission error'
            with self.assertRaises(RuntimeError):
                host.dispatch('run','app',None,uid)
            self.assertIn('rmdir',robot.checked.call_args.args[0])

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
                device.manage(self.projects,'run',name)
                self.assertEqual(os.getsid(children[-1].pid),children[-1].pid)
        second = (self.root/'projects/second/app.log').read_text()
        self.assertIn('listen/endpoints=["tcp/127.0.0.1:17679"]',second)
        self.assertIn('connect/endpoints=["tcp/127.0.0.1:17678"]',second)
        self.assertIn('scouting/multicast/enabled=false',second)
        self.assertIn('scouting/gossip/enabled=false',second)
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
        self.assertIn('active enabled', cmd('deploy'))
        cmd('deploy','two')
        self.assertIn('two active enabled',cmd('installed'))
        self.assertIn('one active disabled',cmd('disable'))
        self.assertIsNone(children[0].poll())
        self.assertIn('one inactive disabled',cmd('stop'))
        self.assertIn('one inactive enabled',cmd('enable'))
        cmd('boot')
        self.assertIn('one active enabled',cmd('status'))
        cmd('restart')
        cmd('deploy')
        self.assertIn('revision=2',cmd('status'))
        self.assertIsNone(children[1].poll())
        original = self.binary.read_bytes()
        self.binary.write_bytes(b'invalid-binary')
        with self.assertRaises(OSError):
            cmd('deploy')
        self.assertIn('one active enabled',cmd('status'))
        self.assertIn('revision=2',cmd('status'))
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
