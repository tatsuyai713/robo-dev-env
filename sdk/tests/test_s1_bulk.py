"""Isolated S1 application registry. No device connection or shared SIM driver."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'tools'))
import s1_sim_units as sim


class Bulk(unittest.TestCase):
    def test_reserved_name(self):
        for args in (['new','all'], ['new','all','--training'], ['build','all'],
                     ['deploy','all'], ['start','all','--supervised']):
            result = subprocess.run([SDK/'s1','project',*args], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('all',result.stderr)

    def test_sim_registry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root/'services'
            binary = root/'sample'
            subprocess.run(['cc','-x','c','-','-o',binary],check=True,
                           input=b'#include <unistd.h>\nint main(){for(;;)pause();}')
            real_popen = subprocess.Popen
            children = []
            def spawn(argv, **kwargs):
                if argv[-1]=='driver':
                    return None
                child = real_popen(argv, **kwargs)
                children.append(child)
                return child
            def run(action,key='all'):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    sim.operation(action,key,binary=binary if action=='deploy' else None)
                return out.getvalue()
            # The shared SIM is not started here (spawn drops the driver), so there is nothing to wait for.
            with patch.multiple(sim,ART=root,STATE=state,ROOT=state/'projects',SDK=Path('/sdk'),
                                ready=lambda timeout=300: root/'hold'), \
                    patch.object(subprocess,'Popen',side_effect=spawn):
                try:
                    for key in ('vision','plan'):
                        self.assertIn(' inactive disabled ',run('deploy',key))
                        (root/'s1-sim'/key/'deployed').mkdir(parents=True)
                    self.assertFalse(children)
                    self.assertEqual(run('start').count(' active disabled '),2)
                    self.assertEqual(run('check').count('SHA256 OK'),2)
                    self.assertEqual(run('status').count(' active disabled '),2)
                    self.assertEqual(run('stop').count(' inactive disabled '),2)
                    self.assertEqual(run('remove').count(' removed'),2)
                    self.assertFalse(list((root/'s1-sim').glob('*/deployed')))
                    self.assertIn('ありません',run('status'))
                    self.assertIn('ありません',run('start'))
                    self.assertEqual(len(children),2)
                finally:
                    for child in children:
                        if child.poll() is None:
                            child.kill()
                        child.wait()
