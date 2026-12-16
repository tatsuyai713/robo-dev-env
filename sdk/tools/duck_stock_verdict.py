"""Summarize a `duck stock sim` MCAP: did the robot stay up, and how far did it walk?

Reads only /microduck/robot_state (robotd's own state, JSON) and the independent MuJoCo pose
/sim/microduck/ground_truth, so it does not depend on how the state bridge is implemented.
Runs in the robotd image (rosbag2_py). Prints one JSON object.
"""
import argparse
import json
import math


def summarize(states, truth, slot='walk', vx=0.):
    """states: robot_state dicts in order; truth: (t_s, x, y, z) MuJoCo samples in order."""
    if len(states) < 2:
        raise ValueError('Need at least two robotd samples')
    t0 = states[0]['t_ns']
    policies = {}
    fallen = 0
    walk_start = walk_end = None
    span = []
    for index, state in enumerate(states):
        policies[state.get('policy')] = policies.get(state.get('policy'), 0) + 1
        fallen += int(bool(state.get('safety', {}).get('fallen')))
        applied = state.get('move', {}).get('applied') or [0., 0., 0.]
        t = (state['t_ns'] - t0) / 1e9
        if state.get('policy') == slot and abs(applied[0]) > 1e-6:
            walk_start = t if walk_start is None else walk_start
            walk_end = t
            span = [span[0] if span else index, index]
    last = states[-1]
    result = dict(samples=len(states), duration_s=round((last['t_ns'] - t0) / 1e9, 3),
                  policy_samples=policies, slot=slot, slot_samples=policies.get(slot, 0),
                  fallen_samples=fallen, fallen_at_end=bool(last.get('safety', {}).get('fallen')),
                  commanded_vx=vx, truth_samples=len(truth))
    if walk_start is not None:
        result['command_window_s'] = [round(walk_start, 3), round(walk_end, 3)]
        result['commanded_distance_m'] = round(vx * (walk_end - walk_start), 3)
    if truth:
        z = [p[3] for p in truth]
        result.update(truth_dx_m=round(truth[-1][1] - truth[0][1], 3),
                      truth_dy_m=round(truth[-1][2] - truth[0][2], 3),
                      trunk_z_start_m=round(z[0], 3), trunk_z_min_m=round(min(z), 3),
                      trunk_z_end_m=round(z[-1], 3))
        if walk_start is not None:
            # The session records one truth sample per robot_state; otherwise match recorder time.
            if len(truth) == len(states):
                first, last_i = span
            else:
                ts = [p[0] for p in truth]
                first = min(range(len(ts)), key=lambda i: abs(ts[i] - ts[0] - walk_start))
                last_i = min(range(len(ts)), key=lambda i: abs(ts[i] - ts[0] - walk_end))
            result['walked_distance_m'] = round(math.hypot(truth[last_i][1] - truth[first][1],
                                                           truth[last_i][2] - truth[first][2]), 3)
            result['walked_dx_m'] = round(truth[last_i][1] - truth[first][1], 3)
    # Upright: no fallen flag at the end and the trunk ended at least 60 % of its standing height.
    standing = max((p[3] for p in truth), default=None)
    upright = not result['fallen_at_end'] and (standing is None or truth[-1][3] >= .6 * standing)
    result['stayed_up'] = bool(upright and fallen == 0)
    return result


def read(bag):
    from geometry_msgs.msg import PoseStamped
    from rclpy.serialization import deserialize_message
    from rosbag2_py import ConverterOptions, SequentialReader, StorageOptions
    from std_msgs.msg import String
    reader = SequentialReader()
    reader.open(StorageOptions(uri=bag, storage_id='mcap'), ConverterOptions('cdr', 'cdr'))
    states, truth = [], []
    while reader.has_next():
        topic, data, stamp = reader.read_next()
        topic = topic[4:] if topic.startswith('/sim/') else topic
        if topic == '/microduck/robot_state':
            states.append(json.loads(deserialize_message(data, String).data))
        elif topic in ('/microduck/ground_truth', '/microduck/sim/ground_truth'):
            p = deserialize_message(data, PoseStamped).pose.position
            truth.append((stamp / 1e9, p.x, p.y, p.z))
    return states, truth


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bag')
    parser.add_argument('--slot', default='walk')
    parser.add_argument('--vx', type=float, default=0.)
    args = parser.parse_args()
    states, truth = read(args.bag)
    print(json.dumps(summarize(states, truth, args.slot, args.vx), allow_nan=False))


if __name__ == '__main__':
    main()
