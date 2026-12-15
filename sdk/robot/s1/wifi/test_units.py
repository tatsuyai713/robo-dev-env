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
        run(b)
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


if __name__=='__main__':
    unittest.main()
