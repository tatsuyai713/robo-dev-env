"""Run with python3 -B -m unittest sdk.tests.test_observe (no machine or ROS required)."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as N
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

from sdk.observation.metrics import Metrics, compare
from sdk.observation import observe


class Observe(unittest.TestCase):
    def test_recording_requires_data_and_summary(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata = root / 'metadata.yaml'
            bag = root / 'test_0.mcap'
            metadata.write_text('rosbag2_bagfile_information:\n  message_count: 4\n')
            self.assertFalse(observe.has_recording(root))
            bag.touch()
            self.assertFalse(observe.has_recording(root))
            bag.write_bytes(b'example')
            self.assertTrue(observe.has_recording(root))
            for summary in ['', '  message_count: 0  ', '  message_count: unknown']:
                metadata.write_text(f'rosbag2_bagfile_information:\n{summary}\n'
                                    '  files:\n    - path: test_0.mcap\n      message_count: 4\n')
                self.assertFalse(observe.has_recording(root))

    def test_live(self):
        host = '127.0.0.1:18080'
        for robot, suffix in [('microduck','live'), ('s1','s1-live')]:
            query = parse_qs(urlsplit(observe.live_url(host,robot)).query)
            self.assertEqual(query['ds.url'], [f'wss://{host}/{suffix}'])
            self.assertEqual(query['robot'], [robot])
        with self.assertRaises(ValueError):
            observe.live_url(host,'s1',True)

    def test_replay(self):
        with TemporaryDirectory() as tmp,patch.object(observe,'ART',Path(tmp)/'artifacts'):
            root = observe.ART/'First run'
            root.mkdir(parents=True)
            bag = root/'記録#1.mcap'
            bag.touch()
            src, nav = observe.bag(root)
            self.assertEqual(src,'/workspace/artifacts/First run/記録#1.mcap')
            self.assertEqual(observe.bag(bag),(src,nav))
            query = parse_qs(urlsplit(observe.replay_url('gateway:8081',nav)).query)
            self.assertEqual(query['ds.url'],['https://gateway:8081/api/file/recordings/First%20run/%E8%A8%98%E9%8C%B2%231.mcap'])
            (root/'other.mcap').touch()
            with self.assertRaises(ValueError):
                observe.bag(root)
            outside = Path(tmp)/'private.mcap'
            outside.touch()
            (root/'outside.mcap').symlink_to(outside)
            with self.assertRaises(ValueError):
                observe.bag(root/'outside.mcap')

    def test_robot_specific_pose(self):
        for name in ['microduck','s1']:
            s = Metrics(name)
            for i,(x,y) in enumerate([(0,0),(3,4),(3,3)]):
                pose = N(position=N(x=x,y=y))
                s.add(s.pose,100_000_000*i,N(pose=pose if name=='microduck' else N(pose=pose)))
            vals = s.values()
            self.assertEqual(vals['position_hz'],10)
            self.assertEqual(vals['path_xy_m'],6)
            self.assertEqual(vals['dy_m'],3)

    def test_policy(self):
        m = Metrics('microduck')
        m.add('/microduck/sdk/policy',1,N(data='{"active":false}'))
        self.assertNotIn('final_goal_distance_m',m.values())
        m.add('/microduck/sdk/policy',2,N(data='{"active":true,"x":0,"y":0,"goal_x":0.3,"goal_y":0.4,"vx":0,"vy":0.2}'))
        self.assertEqual(m.values()['final_goal_distance_m'],0.5)
        self.assertEqual(m.values()['peak_policy_speed_m_s'],0.2)
        s = Metrics('s1')
        s.add('/rl/cmd_vel',1,N(linear=N(x=.3,y=.4)))
        self.assertEqual(s.values()['peak_policy_speed_m_s'],.5)
        with self.assertRaises(ValueError):
            s.add('/rl/distance',1,N(data=float('nan')))

    def test_missing_imu(self):
        m = Metrics('microduck')
        m.add(m.imu,0,N(angular_velocity_covariance=[-1]))
        self.assertNotIn('gyro_z_rms_rad_s',m.values())
        self.assertNotIn('imu_hz',m.values())
        for i,v in enumerate([-2,2]):
            m.add(m.imu,i+1,N(angular_velocity_covariance=[0],angular_velocity=N(z=v)))
        self.assertEqual(m.values()['gyro_z_rms_rad_s'],2)

    def test_differences(self):
        a = dict(robot='s1',metrics={'dx_m':1,'dy_m':2})
        b = dict(robot='s1',metrics={'dx_m':3})
        self.assertEqual(compare(a,b)['delta'],{'dx_m':2})
        with self.assertRaises(ValueError):
            compare(a,dict(robot='microduck',metrics={'dx_m':3}))
        with self.assertRaises(ValueError):
            compare(a,dict(robot='s1',metrics={'imu_hz':50}))

    def test_kde_ssh_requires_host(self):
        with patch.object(observe, 'KDE', True), self.assertRaisesRegex(ValueError, 'ホスト'):
            observe.ssh_command(N(target='user@robot', port=22))

    @patch.object(observe, 'KDE', False)
    def test_robotd(self):
        args = N(target='user@robot', port=2222, zenoh=False)
        with patch.dict(observe.os.environ, {'MICRODUCK_KEY':'/tmp/testing-key'}):
            cmd = observe.ssh_command(args,Path('/tmp/observing.sock'))
        self.assertNotIn('-R',cmd)
        self.assertIn('/tmp/observing.sock:/run/robotd.sock',cmd)
        self.assertIn('/tmp/testing-key',cmd)
        self.assertIn('2222',cmd)
        self.assertEqual(cmd[-1],'user@robot')

    @patch.object(observe, 'KDE', False)
    def test_tunnel(self):
        with patch.object(observe,'service',return_value='router'), patch.object(observe,'output',
                return_value='{"robot-dev-env_default":{"IPAddress":"172.18.0.2"}}'), patch('os.execvp') as execute:
            observe.tunnel(N(target='user@robot',port=22))
            self.assertIn('127.0.0.1:7447:172.18.0.2:7447',execute.call_args[0][1])
            with self.assertRaises(ValueError):
                observe.tunnel(N(target='-invalid@target',port=22))
