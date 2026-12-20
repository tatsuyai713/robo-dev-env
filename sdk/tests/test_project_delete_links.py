"""Project deletion must leave files behind linked artifact parents alone."""
import argparse
import contextlib
import io
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0, str(TOOLS))
import duck_project  # noqa: E402


class ProjectDeleteLinks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.art = self.base/'artifacts'
        self.root = self.base/'app'
        folder = self.root/'walk'
        folder.mkdir(parents=True)
        (folder/'project.json').write_text('{"type":"app","version":2,"robot":"microduck"}')

    def delete(self, func, confirm=None):
        with patch.dict(func.__globals__, ART=self.art, ROOT=self.root, TRAINING=self.base/'training'), \
                patch('builtins.input', return_value='Yes', side_effect=confirm), contextlib.redirect_stdout(io.StringIO()):
            func('walk', False, argparse.ArgumentParser())
        self.assertFalse((self.root/'walk').exists())

    def delete_s1(self, confirm=None):
        with patch('cli_guard.main'), patch('build_caches.build_key', return_value=None), \
                patch('s1_sim_units.ROOT', self.base/'units'):
            self.delete(runpy.run_path(str(TOOLS/'s1-project'))['delete'], confirm)

    def test_s1_linked_sim_root(self):
        outside = self.base/'outside'
        (outside/'walk/host').mkdir(parents=True)
        (outside/'walk/deployed').mkdir()
        self.art.mkdir()
        (self.art/'s1-sim').symlink_to(outside)
        self.delete_s1()
        self.assertTrue((outside/'walk/host').is_dir())
        self.assertTrue((outside/'walk/deployed').is_dir())

    def test_s1_linked_parent_of_empty_run(self):
        outside = self.base/'outside'
        (outside/'walk').mkdir(parents=True)
        self.art.mkdir()
        (self.art/'s1-sim').symlink_to(outside)
        self.delete_s1()
        self.assertTrue((outside/'walk').is_dir())

    def test_s1_link_changed_during_confirmation(self):
        run = self.art/'s1-sim/walk'
        (run/'host').mkdir(parents=True)
        outside = self.base/'outside'
        (outside/'host').mkdir(parents=True)

        def confirm(prompt):
            run.rename(run.with_name('original'))
            run.symlink_to(outside)
            return 'Yes'

        self.delete_s1(confirm)
        self.assertTrue((outside/'host').is_dir())

    def test_s1_regular_run(self):
        run = self.art/'s1-sim/walk'
        (run/'host').mkdir(parents=True)
        (run/'deployed').mkdir()
        self.delete_s1()
        self.assertFalse(run.exists())

    def test_duck_linked_and_regular_outputs(self):
        outside = self.base/'outside'
        (outside/'walk').mkdir(parents=True)
        (outside/'app_walk').write_text('keep')
        binary = self.art/'bin/yocto/x86_64/simapp_walk'
        binary.parent.mkdir(parents=True)
        binary.touch()
        (self.art/'bin/duck-nodes').symlink_to(outside)
        (self.art/'bin/lwrcl').mkdir()
        (self.art/'bin/lwrcl/zenoh').symlink_to(outside)
        with patch('duck_sim_units.registered', return_value=[]), patch.object(duck_project, 'robot_registrations', return_value=[]):
            self.delete(duck_project.delete)
        self.assertTrue((outside/'walk').is_dir())
        self.assertTrue((outside/'app_walk').is_file())
        self.assertFalse(binary.exists())
