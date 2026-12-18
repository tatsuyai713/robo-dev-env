"""Staging tests. Actual SIL/ARM builds are run via sdk/tools/native-self-test."""
from pathlib import Path
import runpy
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[1]


class NativeSelfTest(unittest.TestCase):
    def setUp(self):
        self.stage = runpy.run_path(str(SDK/'tools/native-self-test'))['stage']
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name)/'app'
        self.destination = Path(folder.name)/'copy'
        self.source.mkdir()
        (self.source/'io.yaml').write_text('robot: s1\n')
        (self.source/'main.cpp').write_text('int main(int, char**) { return 1; }')
        (self.source/'CMakeLists.txt').write_text('project(s1_app)\n')

    def test_isolation(self):
        self.assertFalse(self.stage('s1', self.source, self.destination))
        self.assertNotIn('--self-test', (self.source/'main.cpp').read_text())
        self.assertIn('--self-test', (self.destination/'main.cpp').read_text())
        self.assertNotIn('test_logger', (self.source/'CMakeLists.txt').read_text())
        self.assertTrue((self.destination/'test_logger.c').exists())

    def test_reject_overlap_and_wrong_target(self):
        with self.assertRaisesRegex(ValueError, 'overlap'):
            self.stage('s1', self.source, self.source)
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            self.stage('duck', self.source, self.destination)
        self.assertTrue((self.source/'main.cpp').is_file())

    def test_missing_model_record_must_not_skip_reference_check(self):
        (self.source/'model.c').write_text('')
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.stage('s1', self.source, self.destination)
