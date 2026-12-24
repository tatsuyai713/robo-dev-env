"""Pair the C++ APP1 session and device manager over anonymous local sockets."""
import contextlib
from pathlib import Path
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, Mock

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]/'tools'))
import s1_onboard as host
import s1_project_device as device
import s1_once
import projects


class Fixture:
    def __init__(self, process):
        self.process = process
        self.stream = Mock()

    def request(self, cmd, data=b''):
        self.process.stdin.write((cmd+'\n').encode()+data)
        self.process.stdin.flush()
        return self.process.stdout.readline().decode().strip()


class Wireless(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.exe = Path(cls.temp.name)/'test_projects'
        subprocess.run(['g++','-std=c++17','-I'+str(here.parents[1]),str(here/'test_projects.cpp'),
                        '-o',cls.exe],check=True)

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = home/'work'
        self.work.mkdir()
        self.uid = 'S1TEST0000001'
        (home/self.uid).mkdir()
        self.enterContext(patch.object(device,'BASE',str(home)))
        self.enterContext(patch.object(device,'wlan_address',return_value='192.0.2.1'))
        self.enterContext(patch.object(host.units,'ROOT',home))
        self.enterContext(patch.dict(os.environ,S1_APP_TRANSPORT='wifi'))
        self.enterContext(patch.object(host.provision,'USB',side_effect=AssertionError('unexpected USB')))
        self.enterContext(patch.object(projects,'connection',self.connect))
        self.bundle = home/'bundle'
        (self.bundle/'bin').mkdir(parents=True)
        (self.bundle/'lib').mkdir()
        (self.bundle/'lib/libdata.so').write_bytes(bytes(range(256))*1300)
        self.binary = self.bundle/'bin/app'
        self.binary.write_text('#!/bin/sh\necho hello\nexit 6\n')
        self.sock, peer = socket.socketpair()
        def serve():
            with peer, peer.makefile('rwb') as link:
                device.wifi_loop(link,str(self.work/'projects'))
        self.thread = threading.Thread(target=serve,daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join,3)
        self.addCleanup(self.sock.close)

    @contextlib.contextmanager
    def connect(self, uid, resident=None):
        self.assertEqual(uid,self.uid)
        fd = self.sock.fileno()
        with subprocess.Popen([self.exe,str(fd),*([] if resident is None else [resident])],pass_fds=(fd,),stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as child:
            try:
                yield Fixture(child)
            finally:
                child.stdin.close()
                self.assertEqual(child.wait(timeout=10),0)

    def test_registered_session(self):
        host.dispatch('deploy','sample',self.bundle,self.uid)
        with projects.launch(self.uid,'sample',None,None) as app:
            for _ in range(30):
                if app.poll() is not None:
                    break
                time.sleep(.02)
            self.assertEqual(app.code,6)
            self.assertEqual(app.log(),'hello\n')
        self.assertTrue((self.work/'projects/sample/current/bin/app').exists())
        host.dispatch('remove','sample',None,self.uid)

    def test_resident_apps_wait_for_a_start_after_a_stop(self):
        """After s1 estop stop and reset, only starting an app lets the resident apps drive again."""
        subprocess.run(['cc','-x','c','-','-o',self.binary],check=True,
                       input=b'#include <unistd.h>\nint main(){for(;;)pause();}')
        host.dispatch('deploy','sample',self.bundle,self.uid)
        self.addCleanup(host.dispatch,'remove','sample',None,self.uid)
        for action, name, arg, resident in (
                ('status','sample',0,'0'), ('installed','all',0,'0'), ('enable','sample',0,'0'),
                ('start','missing',0,'0'), ('start','sample',0,'1'), ('stop','sample',0,'0'),
                ('restart','sample',0,'1'), ('enable','sample',1,'1'), ('bulk_stop','all',0,'0'),
                ('bulk_start','all',0,'1'), ('bulk_status','all',0,'0'), ('disable','sample',1,'0')):
            with self.subTest(action=action, name=name), self.connect(self.uid, resident) as agent:
                if name == 'missing':
                    self.assertRaises(RuntimeError, projects.request, agent, action, name, arg)
                else:
                    projects.request(agent, action, name, arg)

    def test_temporary(self):
        ports = []
        with s1_once.launch(self.bundle,self.uid,prepare=lambda p,u: ports.append((p,u))) as app:
            self.assertEqual(ports[0][1],None)
            self.assertEqual(app.agent.request('BENCH_KEEP'),'OK')
            for _ in range(20):
                if app.poll() is not None:
                    break
                time.sleep(.02)
            self.assertEqual(app.poll(),6)
            self.assertEqual(app.log(),'hello\n')
        self.assertFalse(list(self.work.glob('projects/once_*')))

    def test_disconnect(self):
        self.binary.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        host.dispatch('deploy','sample',self.bundle,self.uid)
        with self.connect(self.uid) as agent:
            response = projects.request(agent,'supervised','sample')
            self.assertIn('ready',response)
            self.assertTrue(projects.result(agent.request('POLL'))['running'])
        self.assertFalse(list(self.work.glob('projects/once_*')))

    def test_expired_permission_ends_session(self):
        self.binary.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        host.dispatch('deploy','sample',self.bundle,self.uid)
        with self.connect(self.uid) as agent:
            projects.request(agent,'supervised','sample')
            self.assertEqual(agent.request('BENCH_KEEP'),'OK')
            time.sleep(.45)
            self.assertIn('exit',projects.result(agent.request('BENCH_KEEP')))
        self.assertFalse(list(self.work.glob('projects/once_*')))

    def test_invalid_bundle_does_not_desynchronize_next_request(self):
        for payload in (b'[]\n'+bytes(50000), host.pack(self.bundle)+b'extra', host.pack(self.bundle)[:-1]):
            with self.connect(self.uid) as agent, self.assertRaises(RuntimeError):
                projects.request(agent,'deploy','invalid',0,payload)
            with self.connect(self.uid) as agent:
                self.assertEqual(projects.request(agent,'installed','all')['ports'],{})

    def test_two_projects_start_independently_after_both_deploys(self):
        subprocess.run(['cc','-x','c','-','-o',self.binary],check=True,
                       input=b'#include <unistd.h>\nint main(){for(;;)pause();}')
        ids=('vision','plan')
        def running():
            return [bool(device.running(str(self.work/'projects'/key))) for key in ids]
        def call(action, key):
            host.dispatch(action,key,self.bundle,self.uid)
        for key in ids:
            call('deploy',key)
        try:
            self.assertEqual(running(),[False,False])
            device.service(str(self.work/'projects'),'boot','all')
            self.assertEqual(running(),[False,False])
            call('start','vision')
            self.assertEqual(running(),[True,False])
            call('start','plan')
            self.assertEqual(running(),[True,True])
            call('deploy','plan')
            self.assertEqual(running(),[True,False])
            call('start','plan')
            call('stop','vision')
            self.assertEqual(running(),[False,True])
        finally:
            for key in reversed(ids):
                call('remove',key)

    def test_bulk_lifecycle(self):
        subprocess.run(['cc','-x','c','-','-o',self.binary],check=True,
                       input=b'#include <unistd.h>\nint main(){write(1,"OK",2);for(;;)pause();}')
        def batch(action, now=False):
            from contextlib import redirect_stdout
            from io import StringIO
            with redirect_stdout(StringIO()) as out:
                host.dispatch(action,'all',None,self.uid,now=now)
            return out.getvalue()
        for key in ('vision','plan'):
            host.dispatch('deploy',key,self.bundle,self.uid)
        try:
            with self.connect(self.uid) as agent, self.assertRaisesRegex(RuntimeError,'Reserved'):
                projects.request(agent,'remove','all')
            self.assertEqual(batch('status').count(' inactive disabled '),2)
            self.assertEqual(batch('check').count('SHA256 OK'),2)
            self.assertEqual(batch('enable').count(' inactive enabled '),2)
            self.assertEqual(batch('disable').count(' inactive disabled '),2)
            self.assertEqual([line.split()[0] for line in batch('start').splitlines()],['vision','plan'])
            self.assertEqual(batch('status').count(' active disabled '),2)
            self.assertIn('[plan]\nOK',batch('logs'))
            self.assertEqual(batch('restart').count(' active disabled '),2)
            self.assertEqual([line.split()[0] for line in batch('stop').splitlines()],['plan','vision'])
            self.assertEqual(batch('enable',True).count(' active enabled '),2)
            self.assertEqual(batch('disable',True).count(' inactive disabled '),2)
            self.assertEqual(batch('remove').splitlines(),['plan removed','vision removed'])
            self.assertIn('ありません',batch('status'))
        finally:
            batch('remove')

    def test_management(self):
        # A service must stay running and retain its executable identity.
        subprocess.run(['cc','-x','c','-','-o',self.binary],check=True,
                       input=b'#include <unistd.h>\nint main(){write(1,"OK",2);sleep(60);}')
        def call(action):
            host.dispatch(action,'demo',self.bundle,self.uid)
        call('deploy')
        try:
            folder = str(self.work/'projects/demo')
            self.assertFalse(device.running(folder))
            self.assertFalse(device.registration(folder)['enabled'])
            call('start')
            self.assertTrue(device.running(folder))
            call('deploy')
            self.assertFalse(device.running(folder))
            call('start')
            call('installed')
            call('status')
            call('logs')
            call('check')
            call('disable')
            call('enable')
            with self.connect(self.uid) as agent:
                self.assertEqual(agent.request('APP1'),'READY')
                agent.process.stdin.write(b'20000 deploy demo 0\ntruncated')
                agent.process.stdin.flush()
            with self.connect(self.uid) as agent:
                with self.assertRaises(RuntimeError):
                    projects.request(agent,'deploy','demo',0,b'[]\n')
            self.assertTrue(device.running(str(self.work/'projects/demo')))
            call('stop')
            call('start')
            call('restart')
        finally:
            call('remove')
        self.assertFalse((self.work/'projects/demo').exists())

    def test_rejected_command(self):
        with self.connect(self.uid) as agent:
            with self.assertRaisesRegex(RuntimeError,'Unknown project action'):
                projects.request(agent,'boot','all')
        agent = Mock()
        agent.request.return_value = 'REJECTED'
        with self.assertRaisesRegex(RuntimeError,'setup'):
            projects.request(agent,'deploy','demo',0,b'payload')
        agent.request.assert_called_once_with('APP1')
