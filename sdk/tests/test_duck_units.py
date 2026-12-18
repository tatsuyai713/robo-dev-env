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
        config = self.root/'.config/systemd/user'
        (config/'microduck-node-myduck.service').write_text('# Microduck SDK node\n')
        (config/'microduck-node-other.service').write_text('# unmanaged\n')
        self.assertEqual(self.invoke('installed').split(), [b'test', b'myduck'])
        self.invoke('deploy',app)
        self.invoke('disable',option='now')
        self.invoke('stop')
        self.invoke('start')
        self.invoke('remove')
        log=(self.root/'ctl').read_text()
        self.assertNotIn(' enable --now ',log)
        self.assertNotIn(' restart microduck-app_test.service',log)
        self.assertEqual(log.count(' start microduck-app_test.service'),1)
        self.assertIn(' disable --now microduck-app_test.service',log)
        self.assertFalse((self.root/'.microduck/zenoh/bin/app_test').exists())

    def test_standin_instances(self):
        import argparse
        import duck_standin
        self.assertNotEqual(duck_standin.state_dir('a'), duck_standin.state_dir('b'))
        for name in ('', '.', '..', '/tmp', 'a/b'):
            with self.subTest(name=name), self.assertRaises(argparse.ArgumentTypeError):
                duck_standin.state_dir(name)

    def test_per_app_peers(self):
        with patch.object(duck_peers,'ROOT',self.root):
            address='test@192.168.2.3'
            first,port,_=duck_peers.reserve(address,'one',False)
            second,port2,_=duck_peers.reserve(address,'two',False)
            self.assertNotEqual(port,port2)
            self.assertEqual(duck_peers.reserve(address,'one',False)[1],port)
            self.assertIn(duck_peers.load(first)[0],units.peer_config(duck_only=True))
            self.assertNotIn(duck_peers.load(second)[0],units.peer_config([]))

    def test_target_endpoints(self):
        with patch.object(duck_peers,'ROOT',self.root), patch.object(duck_peers,'DEV',self.root):
            one, moved, other = 'test@192.168.2.3', 'test@duck.local', 'test@192.168.2.4'
            port = duck_peers.reserve(one,'one',False)[1]
            legacy = duck_peers.endpoint(one,'two')
            legacy.write_text('tcp/192.168.2.3:21002')
            duck_peers.reserve(other,'one',False)
            expected = sorted([f'tcp/192.168.2.3:{port}','tcp/192.168.2.3:21002'])
            self.assertEqual(duck_peers.target_endpoints(one),expected)
            # Redeploying an app records its target without moving the port.
            self.assertEqual(duck_peers.reserve(one,'two',False)[1:],(21002,'tcp/192.168.2.3:21002'))
            self.assertEqual(duck_peers.load(legacy),('tcp/192.168.2.3:21002',one))
            with patch.object(duck_peers.socket,'gethostbyname',return_value='192.168.2.9'):
                with self.assertRaisesRegex(ValueError,'deploy'):
                    duck_peers.target_endpoints(moved)
                duck_peers.write(legacy,'tcp/192.168.2.3:21002',moved)
                self.assertEqual(duck_peers.target_endpoints(moved),['tcp/192.168.2.9:21002'])
            # An address reused by another board must not resurrect the old port.
            self.assertEqual(duck_peers.target_endpoints(one), [f'tcp/192.168.2.3:{port}'])
            config = duck_peers.peer_config(expected)
            self.assertIn('multicast/enabled=false',config)
            self.assertIn('gossip/autoconnect=[]',config)
            with patch.object(units, 'reachable_endpoints', side_effect=[[], expected]), patch('time.sleep'):
                self.assertEqual(duck_peers.running_endpoints(one), [f'tcp/192.168.2.3:{port}'])
            with patch.object(units,'reachable_endpoints',return_value=[]), \
                    self.assertRaisesRegex(RuntimeError,'No running application'):
                duck_peers.running_endpoints(other)

    def test_bench_session(self):
        import contextlib
        import io
        import json
        from observation import observe
        script = 'cat >/dev/null; echo "Namespace: /duck_123456789abc"; exit '
        def run(counts, code=0):
            @contextlib.contextmanager
            def recorder(path, peers, name):
                self.assertEqual(peers,['tcp/192.168.2.3:21001'])
                path.mkdir()
                yield lambda: None
            out = io.StringIO()
            with patch.object(duck_peers,'DEV',self.root), patch.object(duck_peers,'WORK',self.root/'workspace'), patch.object(duck_peers,'recorder',recorder), \
                    patch.object(observe,'counts',return_value=counts), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    duck_peers.bench('app','tcp/192.168.2.3:21001',['sh','-c',script+str(code)],b'app',False)
                finally:
                    folder = self.root/'workspace/microduck/results/sessions/app'
                    latest = max(folder.glob('bench-*'))
                    self.report = json.loads((latest/'report.json').read_text())
                    self.assertIn('Namespace',(latest/'app.log').read_text())
            return out.getvalue()
        topic = '/duck_123456789abc/microduck/imu'
        self.assertIn('observe replay',run({topic:3}))
        self.assertEqual((self.report['success'],self.report['counts']),(True,{topic:3}))
        for counts in ({}, {topic:0}, {'/duck_aaaaaaaaaaaa/x':2}, {topic:1,'/duck_aaaaaaaaaaaa/x':2}):
            with self.assertRaises(RuntimeError):
                run(counts)
            self.assertFalse(self.report['success'])
        with self.assertRaises(subprocess.CalledProcessError) as failed:
            run({topic:3},9)
        self.assertEqual(failed.exception.returncode,9)
        self.assertFalse(self.report['success'])

    @unittest.skipUnless(duck_kinematics.MODEL.exists(),'No Microduck MJCF checkout')
    def test_link_order(self):
        generated=list(duck_kinematics.generate())
        self.assertEqual(generated,(SDK/'robot/microduck/links.inc').read_text().splitlines())
        self.assertEqual([line.split('"')[5] for line in generated[1:]],JOINTS)
