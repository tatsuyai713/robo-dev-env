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
    def connect(self, uid):
        self.assertEqual(uid,self.uid)
        fd = self.sock.fileno()
        with subprocess.Popen([self.exe,str(fd)],pass_fds=(fd,),stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as child:
            try:
                yield Fixture(child)
            finally:
                child.stdin.close()
                self.assertEqual(child.wait(timeout=10),0)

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
        self.assertFalse(list(self.work.glob('once_*')))

    def test_disconnect(self):
        self.binary.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        with self.connect(self.uid) as agent:
            response = projects.request(agent,'once','once_'+'a'*24,0,host.pack(self.bundle))
            self.assertIn('ready',response)
            self.assertTrue(projects.result(agent.request('POLL'))['running'])
        self.assertFalse(list(self.work.glob('once_*')))

    def test_expired_permission_ends_session(self):
        self.binary.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        with self.connect(self.uid) as agent:
            projects.request(agent,'once','once_'+'a'*24,0,host.pack(self.bundle))
            self.assertEqual(agent.request('BENCH_KEEP'),'OK')
            time.sleep(.45)
            self.assertIn('exit',projects.result(agent.request('BENCH_KEEP')))
        self.assertFalse(list(self.work.glob('once_*')))

    def test_invalid_bundle_does_not_desynchronize_next_request(self):
        for payload in (b'[]\n'+bytes(50000), host.pack(self.bundle)+b'extra', host.pack(self.bundle)[:-1]):
            with self.connect(self.uid) as agent, self.assertRaises(RuntimeError):
                projects.request(agent,'deploy','invalid',0,payload)
            with self.connect(self.uid) as agent:
                self.assertEqual(projects.request(agent,'installed','all')['ports'],{})

    def test_management(self):
        # A service must stay running and retain its executable identity.
        subprocess.run(['cc','-x','c','-','-o',self.binary],check=True,
                       input=b'#include <unistd.h>\nint main(){write(1,"OK",2);sleep(60);}')
        def call(action):
            host.dispatch(action,'demo',self.bundle,self.uid)
        call('deploy')
        try:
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
