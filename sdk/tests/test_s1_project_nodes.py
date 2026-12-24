"""Projects with nodes in sdk/tools/s1-project: their ROS node names.

Loads s1-project as a module (its cli_guard.main call does nothing here) and replaces the robot and SIM
operations (device_action) by a recorder, so nothing is started anywhere."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0, str(TOOLS))
import cli_guard  # noqa: E402


def load_project_cli():
    loader = importlib.machinery.SourceFileLoader('s1_project_cli', str(TOOLS/'s1-project'))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(cli_guard, 'main', lambda *args: None):
        loader.exec_module(module)
    return module


cli = load_project_cli()
ORDER = [('a', None, 'p-a'), ('b', None, 'p-b'), ('c', None, 'p-c')]


class GraphNames(unittest.TestCase):
    """Apps run as the ROS node named by their registered name with - replaced by _: no two may meet."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/'app'
        self.root.mkdir()
        for target, value in (('ROOT', self.root), ('TRAINING', Path(tmp.name)/'training')):
            patcher = mock.patch.object(cli, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def project(self, key, nodes=None):
        folder = self.root/key
        folder.mkdir()
        spec = {'type': 'app', 'version': 2, 'runtime': 'zenoh-peer'}
        if nodes is not None:
            spec['nodes'] = nodes
            for node in nodes:
                (folder/node).mkdir()
                (folder/node/'project.json').write_text('{}')
        (folder/'project.json').write_text(json.dumps(spec))

    def test_clash_between_node_names(self):
        self.project('a', ['b_c'])
        self.assertEqual(cli.graph_clash('a-b-c'), 'a-b_c')
        self.assertIsNone(cli.graph_clash('a-b-d'))
        self.assertIsNone(cli.graph_clash('a-b_c'))  # itself: the exact name is checked elsewhere

    def test_clash_with_a_single_app(self):
        self.project('a_b-c')
        self.assertEqual(cli.graph_clash('a-b-c'), 'a_b-c')
        self.project('x', ['y'])
        self.assertEqual(cli.graph_clash('x_y'), 'x-y')

    def test_node_add_refuses_a_clash(self):
        self.project('a', ['b_c'])
        self.project('a-b', [])
        with self.assertRaises(SystemExit) as raised:
            cli.add_node('a-b', 'c')
        self.assertIn('a-b_c', str(raised.exception))
        self.assertIn('別のノード名', str(raised.exception))
        self.assertFalse((self.root/'a-b'/'c').exists())
        self.assertEqual(json.loads((self.root/'a-b'/'project.json').read_text())['nodes'], [])

    def test_new_refuses_a_clash(self):
        self.project('a', ['b_c'])
        with self.assertRaises(SystemExit) as raised:
            cli.create('a-b-c', 'app')
        self.assertIn('a-b_c', str(raised.exception))
        self.assertFalse((self.root/'a-b-c').exists())


if __name__ == '__main__':
    unittest.main()
