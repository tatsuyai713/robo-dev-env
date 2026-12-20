"""ROS マーカーがカメラと共通の背景、表示物、時刻を使うことを確かめる。"""
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from builtin_interfaces.msg import Time
from visualization_msgs.msg import Marker

from s1_ros2.scene import background, parse_objects
from s1_ros2.world import World


class WorldMarkers(TestCase):
    def setUp(self):
        node = Mock(sim=True)
        node.declare_parameter.return_value.value = ''
        node.tf_frame.side_effect = lambda name: 'sim/' + name
        self.world = World(node)
        self.world.pub.get_subscription_count.return_value = 1

    def markers(self, robot, second=0):
        self.world.update(robot, Time(sec=second))
        result = self.world.pub.publish.call_args.args[0].markers
        self.assertTrue(all(m.header.stamp.sec == second for m in result))
        self.assertEqual([m.id for m in result], list(range(len(result))))
        return result

    def test_court_and_all_objects(self):
        items = [dict(type='sphere', radius=.07, position=[.8, -.25, .07], color=[0, 0, 255], target=True),
                 dict(type='sphere', radius=.05, position=[.8, .25, .05], color=[255, 0, 0], motion='line'),
                 dict(type='box', position=[.8, 0, .1], size=[.1, .1, .2], color=[0, 0, 0])]
        robot = SimpleNamespace(world='ball-court', objects=parse_objects(json.dumps(items)), elapsed=0.)
        markers = self.markers(robot)
        self.assertEqual(len(markers), 9 + 1 + 3)
        for box, marker in zip(background(robot.world)['boxes'], markers):
            self.assertEqual(marker.type, Marker.CUBE)
            self.assertEqual(marker.pose.position.x, box['position'][0])
            self.assertEqual(marker.scale.y, box['size'][1])
            self.assertEqual(round(marker.color.r * 255), box['color'][0])
        first, other, box = markers[-3:]
        self.assertEqual(first.type, Marker.SPHERE)
        self.assertEqual(first.scale.x, .14)
        self.assertEqual(other.pose.position.y, .25)
        self.assertEqual(box.scale.z, .2)
        self.assertEqual(box.color.a, 1.)
        robot.elapsed = 1.
        self.assertAlmostEqual(self.markers(robot, 1)[-2].pose.position.y, .4)

    def test_checkerboard(self):
        robot = SimpleNamespace(world='arena', objects=[], elapsed=0.)
        markers = self.markers(robot)
        self.assertEqual([len(m.points) for m in markers if m.type == Marker.CUBE_LIST], [32, 32])
