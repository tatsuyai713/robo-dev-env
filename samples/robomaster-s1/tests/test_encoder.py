import math
import unittest
from robot.s1.encoder import EncoderTracker


def frame(angle, clock):
    return dict(angle_raw=[angle]*4, speed_raw=[60,-60,-60,60],
                time_raw=[clock]*4, status_raw=[0]*4)


class EncoderTest(unittest.TestCase):
    def test_wrap_both_directions(self):
        tracker=EncoderTracker()
        tracker.update(frame(32766,0xffffffff),65535,1)
        out=tracker.update(frame(1,0),0,2)
        self.assertEqual(out['relative_counts'],[-3,3,-3,3])
        self.assertAlmostEqual(out['chassis']['vx'],math.tau*.05)
        self.assertEqual(out['chassis']['wz'],0)
        self.assertEqual(tracker.update(frame(32766,1),1,3)['relative_counts'],[0]*4)

    def test_gap_and_repeat(self):
        tracker=EncoderTracker()
        tracker.update(frame(0,1),0,1)
        tracker.update(frame(1,2),1,2)
        out=tracker.update(frame(1,2),2,3)
        self.assertEqual(out['reason'],['repeated']*4)
        self.assertIsNone(out['chassis'])
        self.assertEqual(out['relative_counts'],[-1,1,-1,1])
        out=tracker.update(frame(10,3),4,4)
        self.assertEqual(out['segment'],[2]*4)
        self.assertEqual(out['relative_counts'],[0]*4)
        self.assertEqual(tracker.update(frame(11,4),5,200000000)['reason'][0],'time_gap')

    def test_startup(self):
        tracker=EncoderTracker()
        blank=frame(0,0)
        blank['speed_raw']=[0]*4
        self.assertEqual(tracker.update(blank,1,1)['relative_counts'],[None]*4)
        self.assertEqual(tracker.update(frame(31428,1),2,2)['relative_counts'],[0]*4)

    def test_independent_resets(self):
        tracker=EncoderTracker()
        tracker.update(frame(0,50),0,1)
        x=frame(8,51)
        x['angle_raw']=[16384,-1,5,4]
        x['time_raw'][3]=1
        out=tracker.update(x,1,2)
        self.assertEqual(out['reason'],['invalid_angle','ambiguous_half_turn',None,'clock_reset'])
        self.assertEqual(out['relative_counts'],[None,0,-5,0])
        self.assertEqual(tracker.update(frame(4,52),2,3)['reason'][0],'restart')


if __name__=='__main__':
    unittest.main()
