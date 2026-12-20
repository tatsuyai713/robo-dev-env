"""S1 の SIM 記録を読み、VISION、PLAN、追従 APP に応じた測定結果を表示します。"""
import argparse
import json
from pathlib import Path

import numpy as np
import rosbag2_py
from rclpy.serialization import deserialize_message
from rosidl_runtime_py.utilities import get_message

# カメラ画像は大きいので読み込みません。採点用の球の真値は SIM が配信します。
ODOM = '/sim/odom'
BALL = '/sim/sim/ball'
VISION = '/sim/local/ball'
FOLLOW = '/sim/local/follow_rates'
VELOCITY = '/sim/cmd_vel'


def measure(folder):
    report = json.loads((folder / 'report.json').read_text())
    if not report['success']:
        raise ValueError(f'SIM が正常に終了していません: {folder}')
    reader = rosbag2_py.SequentialReader()
    reader.open(rosbag2_py.StorageOptions(uri=str(folder / 'recording'), storage_id='mcap'),
                rosbag2_py.ConverterOptions('', ''))
    types = {t.name: get_message(t.type) for t in reader.get_all_topics_and_types()
             if t.name in (ODOM, BALL, VISION, FOLLOW, VELOCITY)}
    reader.set_filter(rosbag2_py.StorageFilter(topics=list(types)))
    rows = {key: [] for key in types}
    while reader.has_next():
        topic, data, ns = reader.read_next()
        if topic not in types:
            continue
        msg = deserialize_message(data, types[topic])
        if topic == ODOM:
            p = msg.pose.pose.position
            values = [p.x, p.y]
        elif topic == BALL:
            values = [msg.point.x, msg.point.y]
        elif topic == VISION:
            # ImageMarker の ADD は 0、REMOVE は 1。未検出の座標を平均には使いません。
            values = [msg.action == 0]
        else:
            v = msg.twist if topic == FOLLOW else msg
            values = [v.linear.x, v.angular.x, v.angular.y, v.angular.z]
        rows[topic].append([ns * 1e-9, *values])

    # 入門の一体型は Twist、応用版は TwistStamped を送るのでトピックを分けます。
    command = FOLLOW if rows.get(FOLLOW) else VELOCITY
    result = {'session': str(folder), 'camera_frames': report['counts'].get('/sim/camera/image_yuy2', 0),
              'commands': len(rows.get(command, []))}
    # 受信時刻で並べます。ここで測るのは APP が記録に残した指令の頻度です。
    if rows.get(VISION):
        result.update(detections=sum(int(row[1]) for row in rows[VISION]), observations=len(rows[VISION]))
    if rows.get(command):
        cmd = np.array(sorted(rows[command]))
        duration = cmd[-1, 0] - cmd[0, 0]
        if duration > 0:
            result['command_hz'] = round((len(cmd) - 1) / duration, 2)
        result['nonzero_commands'] = int(np.any(cmd[:, 1:] != 0, axis=1).sum())
    if rows.get(ODOM) and rows.get(BALL):
        # 球と車体は同時刻には届かないので、車体の時刻に球の座標を線形補間します。
        robot = np.array(sorted(rows[ODOM]))
        ball = np.array(sorted(rows[BALL]))
        dx, dy = [np.interp(robot[:, 0], ball[:, 0], ball[:, i]) - robot[:, i] for i in (1, 2)]
        distance = np.hypot(dx, dy)
        result['final_distance_m'] = round(float(distance[-1]), 4)
        # 追従指令を送った APP だけを採点します。最初の 3 秒は接近時間として除きます。
        steady = distance[robot[:, 0] >= robot[0, 0] + 3.]
        if result['commands'] and len(steady):
            error = abs(steady - .75)
            result['mean_absolute_error_m'] = round(float(error.mean()), 4)
            result['p95_absolute_error_m'] = round(float(np.percentile(error, 95)), 4)
    log = folder / 'app.log'
    if log.exists():
        content = log.read_text(errors='replace')
        predictions = content.count('PLAN case=') + content.count('PLAN x=')
        if predictions:
            result['plan_predictions'] = predictions
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sessions', nargs='+', type=Path, help='report.json がある SIM のフォルダー')
    for path in parser.parse_args().sessions:
        print(json.dumps(measure(path), ensure_ascii=False, allow_nan=False))
