"""Exercise temporary deployment and interruption without a connected S1."""
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0, str(TOOLS))
import s1_project_device as device
import s1_once
import s1_onboard


class Once(unittest.TestCase):
    def test_sim_exit_and_cancel(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d)/'demo'
            exe.write_text('#!/bin/sh\necho "$PWD" "$S1_NAMESPACE" "$S1_ONESHOT"\nexit 6\n')
            exe.chmod(0o755)
            with s1_once.launch(exe) as session:
                self.assertEqual(session.child.wait(timeout=30), 6)
                self.assertEqual(session.poll(), 6)
                self.assertEqual(session.log().strip(), str(session.path.parent)+' /sim 1')
            self.assertFalse(session.path.parent.exists())
            exe.write_text('#!/bin/sh\nexec sleep 15\n')
            with s1_once.launch(exe) as session:
                self.assertIsNone(session.poll())
            self.assertIsNotNone(session.poll())
            self.assertFalse(session.path.parent.exists())

    def test_device_supervisor_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in ('bin','lib','work'):
                (root/name).mkdir()
            (root/'unit-id').write_text('S1TEST')
            (root/'bin/app').write_text('#!/bin/sh\necho "$S1_ONESHOT"\nexit 9\n')
            script = '''import sys
import s1_project_device as m
m.BASE = sys.argv[1]
m.once(m.BASE+'/work/once', m.BASE+'/work/projects', sys.stdin.buffer, None)
'''
            result = subprocess.run([sys.executable,'-B','-c',script,d],cwd=TOOLS,
                                    input=s1_onboard.pack(root),capture_output=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr)
            output = result.stdout.decode()
            # The supervisor releases the app only after S1_READY is written, so the order is fixed
            # even on a busy machine.
            self.assertRegex(output, r'(?s)\AS1_READY \d+ \d+\n1\n\nS1_EXIT 9\n\Z')
            self.assertEqual([p.name for p in (root/'work').iterdir()], ['units.lock'])

    def test_port_collision_does_not_change_selected_port(self):
        import socket
        with socket.socket() as listener:
            listener.bind(('127.0.0.1',0))
            reserved = listener.getsockname()[1]
            if reserved < 17678:
                self.skipTest('ephemeral port outside S1 range')
            with self.assertRaises(RuntimeError):
                device.free_port([], reserved)
            with self.assertRaises(ValueError):
                device.free_port([], 17677)

    @patch.dict('os.environ', S1_APP_TRANSPORT='usb')
    def test_device_port_is_prepared_before_exec(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home/'bin').mkdir()
            (home/'lib').mkdir()
            (home/'bin/app').write_text('mock')
            (home/'scripts').mkdir()
            workspace = home/'scripts/workspace'
            trace = home/'trace'
            workspace.write_text('#!/bin/sh\necho "$*" >> '+str(trace)+
                                 '\necho "S1_READY 123 19999"\necho "S1_EXIT 0"\n')
            workspace.chmod(0o755)
            class Fake:
                adb = ['adb']
                def shell(self, cmd):
                    if cmd.startswith('ip '):
                        return 'inet 192.0.2.9/24'
                    if cmd.startswith('helper port once_'):
                        return 'S1_PORT 19999'
                    raise AssertionError(cmd)
            @contextmanager
            def stage(*args, **kwargs):
                yield Fake(), 'helper'
            def prepare(port, usb):
                self.assertIsInstance(usb, Fake)
                self.assertEqual(port,19999)
                self.assertFalse(trace.exists())
            with patch.object(s1_onboard, 'staging', stage), \
                 patch.object(s1_onboard.provision, 'DEV_ENV', home), \
                 s1_once.launch(home, 'S1TEST', prepare=prepare) as session:
                self.assertEqual(session.child.wait(timeout=30),0)
                self.assertEqual(session.poll(),0)
            self.assertRegex(trace.read_text(),r'helper once once_[a-f0-9]{24} 192.0.2.9 19999')

    def test_missing_receipt_is_not_success(self):
        with tempfile.TemporaryDirectory() as d:
            output = Path(d)/'app.log'
            output.write_text('S1_READY 100 17678\n')
            with subprocess.Popen([sys.executable,'-c','pass']) as child:
                child.wait(timeout=30)
                session = s1_once.Session(child,output,True)
                with self.assertRaisesRegex(RuntimeError,'cleanup receipt'):
                    session.poll()
                output.write_text('S1_READY 100 17678\r\nS1_EXIT -15\r\n')
                self.assertEqual(session.poll(),-15)
