"""Generate opt-in LWRCL endpoints. Only SDK catalog entries become C++ identifiers."""
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parent
CATALOG = yaml.safe_load((ROOT/'signals.yaml').read_text())


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError('Duplicate YAML key in io.yaml')
        return result


def valid_topic(topic):
    return (isinstance(topic, str) and bool(re.fullmatch(r'(/[A-Za-z_][A-Za-z0-9_]*)+', topic))
            and topic.split('/')[1] != 'sim')


def template(robot):
    lines = ['# 各行の「# 」を外して選択。行頭の空白 2 個を残してください。',
             '# 入力は最新値を保持。出力は Publisher を作るだけで自動送信しません。',
             '# SIM の /sim は自動で付くため、ここでは SDK 共通名を使います。',
             f'robot: {robot}']
    base = {}
    if robot == 's1':
        base = yaml.safe_load((ROOT/'s1_lwrcl/io.yaml').read_text())
        lines += ['# 目標追従モデルの必須 3 信号は省略時も標準値で動作します。',
                  'model: s1_goal_mlp_v1']
    else:
        lines += ['# robotd の関節順。実際の配列は配信元の name も確認してください。',
                  '# left_hip_yaw left_hip_roll left_hip_pitch left_knee left_ankle',
                  '# neck_pitch head_pitch head_yaw head_roll mouth',
                  '# right_hip_yaw right_hip_roll right_hip_pitch right_knee right_ankle']
    for group, entries in CATALOG[robot].items():
        lines += ['', group + ':']
        for key, value in base.get(group, {}).items():
            fields = ', '.join(value['fields'])
            lines.append(f"  # {key}: {{topic: {value['topic']}, type: {value['type']}, fields: [{fields}]}}  # 必須")
        for key, (topic, kind, note) in entries.items():
            lines.append(f'  # {key}: {topic}  # {kind}  {note}')
    return '\n'.join(lines)+'\n'


def read(path, robot):
    """Split model-specific ports from the optional LWRCL signals."""
    try:
        data = yaml.load(path.read_text(), Loader=UniqueLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f'{path}: {exc}') from exc
    if not isinstance(data, dict) or data.get('robot', 's1') != robot:
        raise ValueError(f'{path}: expected {robot} I/O')
    if robot == 'microduck':
        data.pop('robot')
    selected = {}
    for group, entries in CATALOG[robot].items():
        if group not in data or (data[group] is not None and not isinstance(data[group], dict)):
            raise ValueError(f'{path}: expected {group} mapping')
        ports = data[group] = data[group] or {}
        for key, (_, kind, _) in entries.items():
            if key in ports:
                topic = ports.pop(key)
                if not valid_topic(topic):
                    raise ValueError(f'{path}: invalid topic for {key} (use /name without /sim prefix)')
                selected[key] = (group, topic, kind)
    if len({v[1] for v in selected.values()}) != len(selected):
        raise ValueError(f'{path}: duplicate topic')
    if robot == 'microduck' and data != {'inputs': {}, 'outputs': {}}:
        raise ValueError(f'{path}: unknown Microduck signal or setting')
    return data, selected


def render(selected):
    includes = {'atomic', 'memory', 'rclcpp/rclcpp.hpp'}
    libraries = set()
    members, setup, adapters = [], [], {}
    for name, (direction, topic, kind) in selected.items():
        package, _, message = kind.split('/')
        native = kind == 'robomaster_msgs/msg/GimbalCommand'  # sdk/robot/robomaster_msgs has this type.
        if not native and package in ('robomaster_msgs', 'ffmpeg_image_transport_msgs', 'foxglove_msgs'):
            # These IDLs are absent from the native LWRCL image.
            wire = 's1/io/' + name
            adapters[name] = [direction, topic, kind, wire]
            topic, package, message = wire, 'std_msgs', 'String'
        # Absolute ROS names bypass the node namespace. YAML stores logical SDK paths.
        topic = topic.lstrip('/')
        snake = re.sub('([A-Z]+)([A-Z][a-z])', r'\1_\2', message)
        snake = re.sub('([a-z0-9])([A-Z])', r'\1_\2', snake).lower()
        includes.add(f'{package}/msg/{snake}.hpp')
        if not native:
            libraries.add(package)
        typ = f'{package}::msg::{message}'
        if direction == 'inputs':
            members += [f'    {typ}::SharedPtr {name};', f'    std::shared_ptr<void> sub_{name};']
            setup.append(f'        sub_{name} = node->create_subscription<{typ}>("{topic}", 1, '
                         f'[this]({typ}::SharedPtr msg) {{ std::atomic_store(&{name}, msg); }});')
        else:
            members.append(f'    std::shared_ptr<rclcpp::Publisher<{typ}>> {name};')
            setup.append(f'        {name} = node->create_publisher<{typ}>("{topic}", 1);')
    lines = ['#pragma once', *(f'#include <{h}>' for h in sorted(includes)),
             'struct RobotSignals {', *members,
             '    explicit RobotSignals(const std::shared_ptr<rclcpp::Node>& node) {',
             *setup, '    }', '};', '']
    return {'signals.hpp': '\n'.join(lines),
            'signals.cmake': 'set(ROBOT_SIGNAL_LIBS ' + ' '.join(sorted(libraries)) + ')\n'}, adapters


def generate(selected, dest, verify=False):
    files, adapters = render(selected)
    for name, content in files.items():
        path = dest/name
        if not verify:
            path.write_text(content)
        elif not path.is_file() or path.read_text() != content:
            raise ValueError(f'{name} differs from io.yaml. Export again.')
    return adapters
