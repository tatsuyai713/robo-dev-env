"""ArmorHit mapping for collision and IR events, without ROS."""
from unittest import TestCase

from s1_ros2.hits import COLLISION, IR, armor_hit


class TestArmorHit(TestCase):
    def test_collision_and_ir(self):
        for sensor, bit in zip(range(1, 7), (1, 2, 4, 8, 16, 32)):
            impact = dict(sensor_id=sensor, type_raw=0, payload_hex=bytes([16*sensor, 0x34, 0x12]).hex())
            self.assertEqual(armor_hit('sensors/impact', impact), (COLLISION, bit, 0x1234))
            self.assertEqual(armor_hit('sensors/ir_hit', dict(sensor_id=sensor)), (IR, bit, 0))

    def test_unusable(self):
        self.assertIsNone(armor_hit('sensors/ir_hit', dict(sensor_id=0)))
        self.assertIsNone(armor_hit('sensors/ir_hit', dict(sensor_id=7)))
        self.assertIsNone(armor_hit('sensors/impact', dict(sensor_id=1, type_raw=1, payload_hex='110000')))
        self.assertIsNone(armor_hit('sensors/impact', dict(sensor_id=1, type_raw=0, payload_hex='10')))
        self.assertIsNone(armor_hit('sensors/other', dict(sensor_id=1, type_raw=0, payload_hex='100000')))
