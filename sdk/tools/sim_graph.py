"""Keep `s1|duck topic list --sim` and `node list --sim` to the robot that was asked about.

Both robots' SIMs share the desktop's ROS 2 graph and the /sim namespace. The desktop keeps a Microduck LWRCL
observer running (dev-env compose service microduck-observer: node /sim/microduck_lwrcl_observer, topics
/sim/microduck/joint_states and /sim/microduck/lwrcl_status), and Lichtblick's foxglove_bridge keeps the
subscriptions of an earlier session (e.g. /sim/microduck/imu with no publisher). Those entries are not part of an
S1 SIM, and the S1 SIM's topics are not part of a Microduck SIM. This filter drops the other robot's lines and says
how many it dropped.

  ros2 topic list ... | python3 -B sim_graph.py s1 topic
"""
from pathlib import Path
import sys

import yaml

CATALOG = Path(__file__).resolve().parents[1]/'policy/signals.yaml'


def catalog_topics(robot):
    data = yaml.safe_load(CATALOG.read_text())[robot]
    return {entry[0] for group in data.values() if isinstance(group, dict)
            for entry in group.values() if isinstance(entry, list) and entry and isinstance(entry[0], str)}


def foreign(robot, kind, line):
    """True when this line of ros2 topic|node list belongs to the other robot's SIM."""
    name = line.split()[0] if line.split() else ''
    if robot == 's1':
        return name.startswith(('/sim/microduck/', '/sim/microduck_'))
    if kind == 'node':
        return name.startswith('/sim/s1_')
    if not name.startswith('/sim/'):
        return False
    topic = name[len('/sim'):]
    if topic.startswith(SHARED):
        return False
    return topic in OTHER.setdefault('s1', catalog_topics('s1') - catalog_topics('microduck')) or topic.startswith('/camera/')


OTHER = {}
SHARED = ('/tf', '/diagnostics', '/clock', '/rosout', '/parameter_events', '/microduck')


def main(robot, kind):
    other = {'s1': 'Microduck', 'microduck': 'S1'}[robot]
    hidden = 0
    for line in sys.stdin:
        if foreign(robot, kind, line):
            hidden += 1
            continue
        sys.stdout.write(line)
    sys.stdout.flush()
    if hidden:
        command = 'duck' if robot == 's1' else 's1'
        what = 'トピック' if kind == 'topic' else 'ノード'
        why = ('Microduck の SIM を動かしていなくても、デスクトップに常駐する Microduck の観測ノード（microduck_lwrcl_observer）'
               'と Lichtblick の購読の残りが出ます' if robot == 's1' else
               'S1 の SIM を動かしていなくても、Lichtblick の購読の残りが出ることがあります')
        print(f'（{other} の{what} {hidden} 件は表示していません。見るには {command} {kind} list --sim。{why}）',
              file=sys.stderr, flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
