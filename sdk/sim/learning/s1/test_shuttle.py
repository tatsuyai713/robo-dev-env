import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import sys
sys.path.insert(0,str(Path(__file__).parent/"packages/smooth-01"))
import model as shuttle
from model import AMAX, VMAX, Shuttle


class TestShuttle(unittest.TestCase):
    def test_retry_and_lock(self):
        import fcntl
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                with self.assertRaises(SystemExit):
                    shuttle.train(folder)
            finally:
                os.close(fd)
            with patch.object(shuttle, '_train_locked') as worker:
                shuttle.train(folder)
                worker.assert_called_once_with(folder)
            (folder/'metrics.jsonl').write_text('partial')
            with self.assertRaises(SystemExit):
                shuttle.train(folder)
            self.assertEqual((folder/'metrics.jsonl').read_text(), 'partial')

    def test_bounds_and_reversal(self):
        for shape in (-.25, .25):
            policy = Shuttle([.076, 1.3, 1.3, .004, shape])
            x = prev = now = 0.
            for i in range(1200):
                dt = (.05, .057, .062)[i%3]
                now += dt
                v = policy.step(now, x)
                self.assertLessEqual(abs(v), VMAX)
                self.assertLessEqual(abs(v-prev)/dt, AMAX)
                if len(policy.legs)==1 and prev==0. and x>1.:
                    self.assertLess(v,0.)
                x += dt*v
                prev = v
                if policy.stage == 4:
                    break
            self.assertEqual(policy.stage, 4)
            self.assertEqual(prev, 0.)
            for leg in policy.legs:
                self.assertLess(abs(leg['error_m']), .025)

    def test_invalid_profile(self):
        for weights in ([.08,1.3,1.3,.004,0], [.074,1.,1.3,.004,0],
                        [.073,1.3,1.3,.004,float('nan')]):
            with self.assertRaises(ValueError):
                Shuttle(weights)

    def test_saved_run_checks_both_velocity_profiles(self):
        validation = dict(command=dict(excess=0), actual=dict(excess=0),
                          legs=[dict(error_m=.02), dict(error_m=-.02)])
        model = dict(weights=[.074, 1.4, 1.4, .004, 0.], validation=validation,
                     xml_sha256=hashlib.sha256(shuttle.MODEL.read_bytes()).hexdigest())
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder/'model.json'
            path.write_text(json.dumps(model))
            shuttle.train(folder)
            for channel in ('command', 'actual'):
                for invalid in (None, {}, dict(excess=False), dict(excess=.01)):
                    with self.subTest(channel=channel, invalid=invalid):
                        model['validation'] = {**validation, channel: invalid}
                        path.write_text(json.dumps(model))
                        with self.assertRaises(SystemExit):
                            shuttle.train(folder)

    def test_no_progress(self):
        policy = Shuttle([.074,1.4,1.4,.004,0.])
        self.assertEqual(policy.step(29, 0.), policy.cruise)


if __name__ == '__main__':
    unittest.main()
