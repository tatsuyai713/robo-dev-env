"""Map gateway hit events to robomaster_msgs/ArmorHit fields. No ROS imports."""

COLLISION, IR = 0, 1


def armor_hit(key, value):
    """Return (type, location bit mask, level) or None for an unusable event.

    sensors/impact: stock hit callback; only type_raw 0, a collision measured
    by the panel microphone, is mapped. sensors/ir_hit: the IR receiver push.
    Sensor ids 1..6 are rear, front, left, right, upper left, upper right,
    which are ArmorHit bits 1, 2, 4, 8, 16, 32.
    """
    sensor = value.get('sensor_id')
    if type(sensor) is not int or not 1 <= sensor <= 6:
        return None
    location = 1 << (sensor - 1)
    if key == 'sensors/ir_hit':
        return IR, location, 0
    if key != 'sensors/impact' or value.get('type_raw') != COLLISION:
        return None
    raw = bytes.fromhex(value['payload_hex'])
    if len(raw) < 3:
        return None
    return COLLISION, location, int.from_bytes(raw[1:3], 'little')
