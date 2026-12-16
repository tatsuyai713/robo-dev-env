"""Exercise the remote unit entry point with local, unprivileged host fixtures."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SDK/'tools'))
import duck_peers
import duck_kinematics
sys.path.insert(0,str(SDK))
from robot.microduck.robotd import JOINTS
from robot.s1.wifi import units


class DuckServices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.script = (SDK/'tools/duck-unit').read_text().replace('# INSERT_PEER',(SDK/'tools/duck-peer').read_text())
        self.script = self.script.replace('test "$(uname -m)" = aarch64','true')
        self.script = self.script.replace('test -S /run/robotd.sock','true')
        self.script = self.script.replace('test -r /opt/zenoh-libs/lib/libstd_msgs.so && test -r /opt/zenoh/lib/libzenohc.so','true')
        self.script = self.script.replace('/etc/machine-id',str(self.root/'id'))
        (self.root/'id').write_text('123456789abcdef0')
        for tool, body in [('loginctl','echo Linger=yes'),('systemctl','echo "$*" >>"$HOME/ctl"')]:
            file=self.root/tool
            file.write_text('#!/bin/sh\n'+body+'\n')
            file.chmod(0o700)

    def invoke(self,action,data=b'',option=None,ok=True):
        binary='bench_test' if action=='bench' else 'app_test'
        arg=option or hashlib.sha256(data).hexdigest()
        result=subprocess.run(['sh','-c',self.script,'duck',action,binary,arg,'21101'],
                              env=dict(HOME=str(self.root),PATH=str(self.root)+':'+os.environ['PATH'],
                                       ROS_DOMAIN_ID='42'),
                              input=data,capture_output=True)
        self.assertEqual(result.returncode==0,ok,result.stderr)
        return result.stdout

    def test_once_verified_cleanup(self):
        app=b'#!/bin/sh\necho "$DUCK_NAMESPACE ${ROS_DOMAIN_ID:-default} $DUCK_PORT"\n'
        self.assertIn(b'/duck_123456789abc default 21101',self.invoke('bench',app))
        self.invoke('bench',app,'0'*64,False)
        self.invoke('bench',b'#!/bin/sh\nexit 9\n',ok=False)
        self.assertFalse(list(self.root.glob('.duck-session-*')))
        self.assertFalse((self.root/'.microduck').exists())

    def test_systemd(self):
        app=b'#!/bin/sh\nexit 0\n'
        self.invoke('deploy',app)
        self.assertIn(b'test',self.invoke('installed'))
        self.invoke('deploy',app)
        self.invoke('disable',option='now')
        self.invoke('stop')
        self.invoke('start')
        self.invoke('remove')
        log=(self.root/'ctl').read_text()
        self.assertEqual(log.count(' enable --now '),1)
        self.assertIn(' restart microduck-app_test.service',log)
        self.assertIn(' disable --now microduck-app_test.service',log)
        self.assertFalse((self.root/'.microduck/zenoh/bin/app_test').exists())

    def test_per_app_peers(self):
        with patch.object(duck_peers,'ROOT',self.root):
            address='test@192.168.2.3'
            first,port,_=duck_peers.reserve(address,'one',False)
            second,port2,_=duck_peers.reserve(address,'two',False)
            self.assertNotEqual(port,port2)
            self.assertEqual(duck_peers.reserve(address,'one',False)[1],port)
            self.assertIn(first.read_text(),units.peer_config(duck_only=True))
            self.assertNotIn(second.read_text(),units.peer_config([]))

    @unittest.skipUnless(duck_kinematics.MODEL.exists(),'No Microduck MJCF checkout')
    def test_link_order(self):
        generated=list(duck_kinematics.generate())
        self.assertEqual(generated,(SDK/'robot/microduck/links.inc').read_text().splitlines())
        self.assertEqual([line.split('"')[5] for line in generated[1:]],JOINTS)
