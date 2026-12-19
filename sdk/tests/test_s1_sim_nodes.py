"""SIM launch of the nodes of a project (s1 sim PROJECT), without Docker or a SIM."""
from pathlib import Path
import sys
import tempfile
import time
import unittest

TOOLS = Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0, str(TOOLS))
import s1_once


class SimNodes(unittest.TestCase):
    def test_node_environment(self):
        # A node runs under its registered name with - replaced by _ (as on the robot). Only a
        # time-limited run gets S1_ONESHOT=1; the log stays where the session asked for it.
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d)/'s1_app'
            exe.write_text('#!/bin/sh\necho "$S1_PROJECT_NODE" "$S1_NAMESPACE" "[${S1_ONESHOT:-}]"\n')
            exe.chmod(0o755)
            for oneshot, flag in ((False, '[]'), (True, '[1]')):
                log = Path(d)/f'node-{oneshot}.log'
                with s1_once.launch(exe, node='aud_talker', oneshot=oneshot, log=log) as app:
                    self.assertEqual(app.child.wait(timeout=30), 0)
                self.assertEqual(log.read_text().strip(), f'aud_talker /sim {flag}')
            with s1_once.launch(exe) as app:
                app.child.wait(timeout=30)
                self.assertRegex(app.log().strip(), r'^once_[0-9a-f]{24} /sim \[1\]$')

    def test_wait_sim_stops_with_the_sim(self):
        # A SIM that ends while it starts fails at once with a Japanese message (no success printed).
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, '準備の途中で終了'):
            s1_once.wait_sim(lambda: False, timeout=60)
        self.assertLess(time.monotonic()-started, 20)


if __name__ == '__main__':
    unittest.main()
