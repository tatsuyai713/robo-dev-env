import sys, tempfile, stat, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import unittest.mock
import provision as implementation
from provision import (SCRATCH, SDK, SCRIPT_PATH, LOG, PYTHON, WORK, BASE, KEY,
                       patched, provision, digest)
STUB = b'G_SCRIPT_FINISH = True\n\nwhile not G_SCRIPT_FINISH:\n    break\n'
PROFILE_STUB = STUB.replace(implementation.MARKER, b'\n# S1 SDK vision profile. Test fixture\n' + implementation.MARKER)
STOCK = digest(STUB)

class Fake:
    serial='local_sim'
    adb=['no-hardware']
    def __init__(self,root,profile):
        self.root=root
        self.profile=profile
        self.ps=False
        self.booted=False
        self.path(SCRATCH).parent.mkdir(parents=True)
        self.install(SCRATCH,PROFILE_STUB if profile else STUB,600)
        if profile:
            self.install(SCRIPT_PATH,(SDK/'sdk.sh').read_bytes(),700)
            self.install(SCRATCH+'.bak',STUB,600)
            self.install(LOG,b'dji_vision stopped\ndji_camera stopped\ndji_sw_uav stopped\nSDK profile ready\n',600)
    def path(self,p): return self.root / p[1:]
    def robot_serial(self): return None
    def pull(self,p): return self.path(p).read_bytes()
    def shell(self,c):
        if c.startswith(PYTHON) and 's1_safe_boot' in c:return '0'
        if 'sdk.disabled' in c:return ''
        if c.startswith('ip -4'):return 'inet 192.168.0.1/24'
        if c.startswith('rmdir'):
            p=self.path(c.split()[1])
            if p.exists(): p.rmdir()
            return ''
        raise ValueError(c)
    def checked(self,c):
        if c.startswith(PYTHON):
            self.ps=True
            return
        for cmd in c.split(' && '):
            if cmd.startswith('umask ') or cmd=='sync' or cmd.startswith('busybox chown'):continue
            if cmd.startswith('mkdir -p '):self.path(cmd.split()[-1]).mkdir(parents=True,exist_ok=True)
            elif cmd.startswith('chmod '):
                self.path(cmd.split()[-1]).chmod(int(cmd.split()[1],8))
            elif cmd.startswith('rm -f '):
                for p in cmd.split()[2:]: self.path(p).unlink(missing_ok=True)
            elif cmd.startswith('rmdir '):
                p=self.path(cmd.split()[1])
                p.rmdir()
            else:raise ValueError(cmd)
    def inspect(self,paths):
        meta={}
        for p in paths:
            file=self.path(p)
            if file.exists():
                s=file.stat()
                uid=29051 if p.startswith(WORK) else 0
                meta[p]=[stat.S_IFMT(s.st_mode),uid,uid,stat.S_IMODE(s.st_mode),s.st_size]
        return meta
    def install(self,p,data,mode):
        if p==SCRATCH: compile(data,SCRATCH,'exec')
        self.path(p).write_bytes(data)
        self.path(p).chmod(int(str(mode),8))
    def run(self,args):
        assert args==self.adb+['reboot']
        self.ps=False;self.booted=True
    def running(self):return self.ps
class ProvisionTest(unittest.TestCase):
    def test_stock_and_profile(self):
        self.enterContext(unittest.mock.patch.multiple(implementation, STOCK=STOCK, PROFILE=digest(PROFILE_STUB)))
        for profile in [False,True,'recovery']:
            with tempfile.TemporaryDirectory() as d:
                binary = Path(d)/'s1_wifi'
                binary.write_bytes(bytes.fromhex('7f454c460101' + '00'*12 + '2800'))
                self.enterContext(unittest.mock.patch.object(implementation, 'BINARY', binary))
                pair=Path(d)/'backup'
                pair.mkdir()
                usb=Fake(Path(d)/'device',profile is True)
                if profile == 'recovery':
                    recovery = usb.pull(SCRATCH) + b'\n# pre-existing recovery configuration\n'
                    self.enterContext(unittest.mock.patch.object(implementation, 'RECOVERY_BASE', digest(recovery)))
                    usb.install(SCRATCH, recovery, 600)
                original=usb.pull(SCRATCH)
                provision(usb,pair,'setup')
                assert usb.ps and not usb.booted
                assert usb.pull(SCRATCH)==patched(original)
                assert (pair/'key').stat().st_mode & 0o777 == 0o600
                key = usb.pull(KEY)
                assert len(key)==32 and key==(pair/'key').read_bytes()
                assert (pair/'address').read_text().strip()=='192.168.0.1'
                # Simulate reinstalling from a new PC with no prior backups.
                pair=Path(d)/'new-pc'
                pair.mkdir()
                if profile is True:
                    usb.path(SCRATCH+'.bak').unlink()
                provision(usb,pair,'setup')
                backup = pair/'original'/'dji_scratch.py.bak'
                self.assertEqual(backup.read_bytes(), original if profile == 'recovery' else STUB)
                self.assertFalse(list(pair.glob('setup-*')))
                inode = backup.stat().st_ino
                provision(usb,pair,'setup')
                self.assertEqual(backup.stat().st_ino, inode)
                self.assertFalse(list(pair.glob('setup-*')))
                assert usb.pull(KEY)==key and usb.pull(SCRATCH)==patched(original)
                if profile is True:assert usb.pull(SCRIPT_PATH)==(SDK/'sdk.sh').read_bytes()
                usb.install(WORK+'/user',b'fake',700)
                for mode in ('pause','resume'):
                    provision(usb,pair,mode)
                    assert usb.booted
                    usb.booted=False
                    assert usb.path(implementation.DISABLED).exists()==(mode=='pause')
                    assert usb.pull(KEY)==key and usb.pull(WORK+'/user')==b'fake'
                    assert usb.pull(SCRATCH)==patched(original)
                provision(usb,pair,"restore-check")
                assert usb.pull(SCRATCH)==patched(original)
                provision(usb,pair,'restore')
                assert usb.booted and not usb.ps and digest(usb.pull(SCRATCH))==(digest(original) if profile == 'recovery' else STOCK)
                assert not usb.path(BASE).exists()
                assert not usb.path(SCRIPT_PATH).exists()
                provision(usb,pair,'restore')
                assert usb.booted and not usb.ps and digest(usb.pull(SCRATCH))==(digest(original) if profile == 'recovery' else STOCK)
                usb.install(SCRATCH,b'changed',600)
                try:provision(usb,pair,'setup')
                except SystemExit:pass
                else:raise AssertionError('allowed modified file')
                assert not usb.path(BASE).exists() and usb.pull(SCRATCH)==b'changed'


if __name__ == '__main__':
    unittest.main()
