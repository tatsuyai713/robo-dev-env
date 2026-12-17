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
            raise ValueError('io.yaml に同じキーが 2 回あります（行 {}）'.format(node.start_mark.line + 1))
        return result


def valid_topic(topic):
    return (isinstance(topic, str) and bool(re.fullmatch(r'(/[A-Za-z_][A-Za-z0-9_]*)+', topic))
            and topic.split('/')[1] != 'sim')


def template(robot, legacy=False):
    lines = ['# 各行の「# 」を外して選択。行頭の空白 2 個を残してください。',
             '# 入力は最新値を保持。出力は Publisher を作るだけで自動送信しません。',
             '# SIM の /sim は自動で付くため、ここでは SDK 共通名を使います。',
             f'robot: {robot}']
    base = {}
    if robot == 's1' and legacy:
        # Fixed goal model of `s1 policy` and `learn`. Projects use the plain catalog.
        base = yaml.safe_load((ROOT/'s1_lwrcl/io.yaml').read_text())
        lines += ['# 目標追従モデルの必須 3 信号は省略時も標準値で動作します。',
                  'model: s1_goal_mlp_v1']
    elif robot != 's1':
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
            if key not in base.get(group, {}):
                lines.append(f'  # {key}: {topic}  # {kind}  {note}')
    return '\n'.join(lines)+'\n'


def read(path, robot, extra=False):
    """Split model-specific ports from the optional LWRCL signals.

    extra=True leaves other top-level keys (timers, model) to the caller, as for S1 projects."""
    try:
        data = yaml.load(path.read_text(), Loader=UniqueLoader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, 'problem_mark', None)
        where = f'{mark.line + 1} 行 {mark.column + 1} 文字目: ' if mark else ''
        raise ValueError(f'{path} を YAML として読めません（{where}{getattr(exc, "problem", None) or exc}）') from None
    except ValueError as exc:  # UniqueLoader
        raise ValueError(f'{path}: {exc}') from None
    if not isinstance(data, dict) or data.get('robot', 's1') != robot:
        raise ValueError(f'{path}: {robot} の io.yaml ではありません（robot: の行と、inputs と outputs の区画を確認してください）')
    if robot == 'microduck':
        data.pop('robot')
    selected = {}
    for group, entries in CATALOG[robot].items():
        if group not in data or (data[group] is not None and not isinstance(data[group], dict)):
            raise ValueError(f'{path}: {group}: の区画がないか、「名前: トピック」の形になっていません')
        ports = data[group] = data[group] or {}
        for key, (_, kind, _) in entries.items():
            if key in ports and not isinstance(ports[key], dict):  # a dict is a fixed goal-model port
                topic = ports.pop(key)
                if not valid_topic(topic):
                    raise ValueError(f'{path}: {key} のトピック名が正しくありません（/name の形で、/sim は付けません）')
                selected[key] = (group, topic, kind)
    if len({v[1] for v in selected.values()}) != len(selected):
        raise ValueError(f'{path}: 同じトピックを 2 つの信号に使っています')
    if robot == 'microduck' and not extra and data != {'inputs': {}, 'outputs': {}}:
        raise ValueError(f'{path}: Microduck にない信号か設定があります（duck io で一覧を確認してください）')
    return data, selected


def endpoint(name, direction, topic, kind):
    """C++ type, relative topic, link library and SIM adapter of one catalog signal."""
    package, _, message = kind.split('/')
    native = kind == 'robomaster_msgs/msg/GimbalCommand'  # sdk/robot/robomaster_msgs has this type.
    adapter = None
    if not native and package in ('robomaster_msgs', 'ffmpeg_image_transport_msgs', 'foxglove_msgs'):
        # These IDLs are absent from the native LWRCL image.
        wire = 's1/io/' + name
        adapter = [direction, topic, kind, wire]
        topic, package, message = wire, 'std_msgs', 'String'
    snake = re.sub('([A-Z]+)([A-Z][a-z])', r'\1_\2', message)
    snake = re.sub('([a-z0-9])([A-Z])', r'\1_\2', snake).lower()
    # Absolute ROS names bypass the node namespace. YAML stores logical SDK paths.
    return dict(type=f'{package}::msg::{message}', topic=topic.lstrip('/'),
                include=f'{package}/msg/{snake}.hpp', library=None if native else package, adapter=adapter)


def render(selected):
    includes = {'atomic', 'memory', 'rclcpp/rclcpp.hpp'}
    libraries = set()
    members, setup, adapters = [], [], {}
    for name, (direction, topic, kind) in selected.items():
        port = endpoint(name, direction, topic, kind)
        if port['adapter']:
            adapters[name] = port['adapter']
        includes.add(port['include'])
        if port['library']:
            libraries.add(port['library'])
        typ, topic = port['type'], port['topic']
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
            raise ValueError(f'{name} が io.yaml と合いません。project generate か project new --from で作り直してください')
    return adapters
