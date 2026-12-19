"""Projects with nodes in sdk/tools/s1-project: the supervised start of all nodes and their ROS node names.

Loads s1-project as a module (its cli_guard.main call does nothing here) and replaces the robot and SIM
operations (device_action) by a recorder, so nothing is started anywhere."""
import argparse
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


class SupervisedNodes(unittest.TestCase):
    """s1 project start PROJECT --supervised: stops exactly the nodes this command started."""

    def run_with(self, fail=None, error=RuntimeError('Stop p-b before start'), stop_error=None):
        calls = []

        def device_action(args):
            calls.append((args.action, args.name, args.supervised))
            if (args.action, args.name) == fail:
                raise error
            if args.action == 'stop' and stop_error and args.name == stop_error[0]:
                raise stop_error[1]
        args = argparse.Namespace(action='start', name='p', supervised=True, sim=True)
        with mock.patch.object(cli, 'device_action', device_action), mock.patch.object(cli, 'warn') as warn:
            try:
                cli.supervised_nodes(args, ORDER)
            except BaseException as exc:
                return calls, warn, exc
        return calls, warn, None

    def test_all_started_then_stopped_in_reverse(self):
        calls, warn, exc = self.run_with()
        self.assertIsNone(exc)
        self.assertEqual(calls, [('start', 'p-a', False), ('start', 'p-b', False), ('start', 'p-c', True),
                                 ('stop', 'p-b', False), ('stop', 'p-a', False)])
        warn.assert_not_called()

    def test_resident_node_is_left_running(self):
        # p-b already runs as a resident: its start is refused, and this command must not stop it.
        calls, _, exc = self.run_with(fail=('start', 'p-b'))
        self.assertIsInstance(exc, RuntimeError)
        self.assertEqual(calls, [('start', 'p-a', False), ('start', 'p-b', False), ('stop', 'p-a', False)])

    def test_refused_start_by_exit_is_left_running(self):
        calls, _, exc = self.run_with(fail=('start', 'p-b'), error=SystemExit('p-b は動作中です'))
        self.assertIsInstance(exc, SystemExit)
        self.assertNotIn(('stop', 'p-b', False), calls)

    def test_interrupted_start_is_stopped(self):
        # Ctrl+C (or SIGTERM, SIGHUP) while p-b starts: it may be running, so it is stopped too.
        calls, _, exc = self.run_with(fail=('start', 'p-b'), error=KeyboardInterrupt())
        self.assertIsInstance(exc, KeyboardInterrupt)
        self.assertEqual(calls[-2:], [('stop', 'p-b', False), ('stop', 'p-a', False)])

    def test_failed_stop_does_not_keep_the_others_running(self):
        for error in (RuntimeError('timeout'), SystemExit('接続できません'), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                calls, warn, exc = self.run_with(stop_error=('p-b', error))
                self.assertIsNone(exc)
                self.assertEqual(calls[-2:], [('stop', 'p-b', False), ('stop', 'p-a', False)])
                warn.assert_called_once()
                self.assertIn('p-b', warn.call_args[0][0])
                self.assertIn('s1 project stop p --sim', warn.call_args[0][0])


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
