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
                  '# right_hip_yaw right_hip_roll right_hip_pitch right_knee right_ankle',
                  '# 似た名前の信号: 歩かせる指令は outputs の velocity（sdk_velocity は以前の SDK との互換用）。',
                  '# duck_bridge の状態は inputs の robot_status（/microduck/status）。status は PC の観測ノード用で、アプリには不要です。']
    for group, entries in CATALOG[robot].items():
        lines += ['', group + ':']
        for key, value in base.get(group, {}).items():
            fields = ', '.join(value['fields'])
            lines.append(f"  # {key}: {{topic: {value['topic']}, type: {value['type']}, fields: [{fields}]}}  # 必須")
        rest = [key for key in entries if key not in base.get(group, {})]
        advanced = [key for key in rest if key in ADVANCED]
        if advanced:
            rest = [key for key in rest if key not in ADVANCED] + [None] + advanced
        for key in rest:
            if key is None:
                lines.append('# ---- 上級・内部用（SDK のサンプルやノード同士の通信で使います。最初は選ばなくてかまいません）')
                continue
            topic, kind, note = entries[key]
            lines.append(f'  # {key}: {topic}  # {kind}  {note}')
    return '\n'.join(lines)+'\n'


# Catalog signals listed last in the io.yaml template, under their own heading: internal to SDK examples.
ADVANCED = ('camera_patches', 'ball', 'follow_rates', 'hello')


class Signals(dict):
    """Preserve existing (group, topic, type) tuples and carry the opt-in QoS overrides."""

    def __init__(self):
        super().__init__()
        self.qos = {}
        self.ingress = set()
        self.runtime = {}


def read_qos(path, spec, selected):
    if not isinstance(spec, dict):
        raise ValueError(f'{path}: qos は信号名ごとの設定です')
    for name, options in spec.items():
        if (name not in selected or not isinstance(options, dict) or not options or
                set(options) - {'depth', 'reliability'}):
            raise ValueError(f'{path}: qos.{name} は選択した信号に depth、reliability を指定してください')
        depth = options.get('depth', 1)
        reliability = options.get('reliability', 'reliable')
        if type(depth) is not int or not 1 <= depth <= 32 or reliability not in ('reliable', 'best_effort'):
            raise ValueError(f'{path}: qos.{name} は depth 1〜32、reliability reliable または best_effort です')
        selected.qos[name] = f'rclcpp::QoS({depth}).{reliability}()'


def qos_cpp(selected, name):
    return getattr(selected, 'qos', {}).get(name, '1')


def relay_routes(path, spec, selected, robot):
    directions = ('native_to_zenoh', 'zenoh_to_native')
    if not isinstance(spec, dict) or not spec or set(spec) - set(directions):
        raise ValueError(f'{path}: relay には native_to_zenoh、zenoh_to_native の信号名リストを指定してください')
    routes = {}
    for direction, names in spec.items():
        if not isinstance(names, list) or not names:
            raise ValueError(f'{path}: relay.{direction} は空でないリストで指定してください')
        for name in names:
            if not isinstance(name, str) or name not in selected:
                raise ValueError(f'{path}: relay の {name!r} は inputs または outputs に宣言してください')
            group, topic, kind = selected[name]
            if topic in routes:
                raise ValueError(f'{path}: relay で同じトピックを複数回または双方向に指定できません: {topic}')
            port = endpoint(name, group, topic, kind)
            if port['adapter']:
                raise ValueError(f'{path}: relay は SIM アダプター専用の型 {kind} に対応していません')
            if direction == 'zenoh_to_native':
                # Zenoh peers do not authenticate commands. Restrict inbound traffic to
                # timestamped observations with a known schema and a canonical topic.
                checked = {'s1': {'pose': 'odometry', 'imu': 'imu', 'camera_yuy2': 'gal_yuy2', 'camera_gray': 'gal_gray', 'camera_patches': 'gal_gray', 'camera_small': 'gal_gray', 'joints': 'joints', 'ball': 'ball'},
                           'microduck': {'odom': 'odometry', 'pose': 'pose', 'imu': 'imu'}}[robot]
                if group != 'inputs' or name not in checked or topic != CATALOG[robot]['inputs'][name][0]:
                    raise ValueError(f'{path}: zenoh_to_native は標準トピックの {", ".join(checked)} のみです。'
                                     '外部指令・目標・トピックの変更には対応していません')
                selected.ingress.add(name)
                port['sensor'] = checked[name]
            port['qos'] = selected.qos.get(name, 'rclcpp::QoS(1)')
            routes[topic] = (direction, port)
    return routes


def read_runtime(path, spec, robot):
    """Optional S1 setting: ipc_group, the Native domain shared with the other apps of the group."""
    if robot != 's1' or not isinstance(spec, dict) or set(spec) != {'ipc_group'}:
        raise ValueError(f'{path}: runtime には S1 の ipc_group を指定してください')
    group = spec['ipc_group']
    if not isinstance(group, str) or not re.fullmatch('[a-z][a-z0-9_-]{0,31}', group):
        raise ValueError(f'{path}: runtime.ipc_group は英小文字で始まる 32 文字以内の名前'
                         '（英小文字、数字、_、-）です')
    return {'ipc_group': group}


def read(path, robot, extra=False, relay_out=None):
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
    selected = Signals()
    for group, entries in CATALOG[robot].items():
        if group not in data or (data[group] is not None and not isinstance(data[group], dict)):
            raise ValueError(f'{path}: {group}: の区画がないか、「名前: トピック」の形になっていません')
        ports = data[group] = data[group] or {}
        for key, (_, kind, _) in entries.items():
            if key in ports and not isinstance(ports[key], dict):  # a dict is a fixed goal-model port
                topic = ports.pop(key)
                if not valid_topic(topic):
                    raise ValueError(f'{path}: {key} のトピック名が正しくありません（/name の形で、/sim は付けません）')
                if key in selected:
                    # ball is in both lists of the catalog; one node either sends or receives it.
                    raise ValueError(f'{path}: {key} を inputs と outputs の両方で選んでいます。1 つのノードでは'
                                     'どちらか片方だけにしてください（送るノードは outputs、受け取るノードは inputs）')
                selected[key] = (group, topic, kind)
    if len({v[1] for v in selected.values()}) != len(selected):
        raise ValueError(f'{path}: 同じトピックを 2 つの信号に使っています')
    if 'qos' in data:
        read_qos(path, data.pop('qos'), selected)
    if 'relay_auth' in data and ('relay' not in data or robot != 's1' or data['relay_auth'] != 'hmac-sha256'):
        raise ValueError(f'{path}: relay_auth は S1 の relay: と一緒に、relay_auth: hmac-sha256 の形でだけ書けます。'
                         'relay: を書くか、relay_auth の行を消してください')
    relayed = 'relay' in data
    if relayed:
        routes = relay_routes(path, data.pop('relay'), selected, robot)
        if data.pop('relay_auth', None):
            inputs = [port for direction, port in routes.values() if direction == 'zenoh_to_native']
            if not inputs:
                raise ValueError(f'{path}: relay_auth には relay.zenoh_to_native の入力が必要です。'
                                 'zenoh_to_native に pose か imu を書くか、relay_auth の行を消してください')
            for topic, (direction, port) in routes.items():
                if direction != 'zenoh_to_native':
                    continue
                if port.get('sensor') not in ('imu', 'odometry'):
                    name = next(key for key, value in selected.items() if value[1] == topic)
                    raise ValueError(f'{path}: relay_auth の署名（HMAC）が付くのは pose と imu だけです。'
                                     f'relay.zenoh_to_native から {name} を外すか、relay_auth の行を消してください')
                port['auth'] = True
        if relay_out is not None:
            relay_out.update(routes)
    if 'runtime' in data:
        selected.runtime = read_runtime(path, data.pop('runtime'), robot)
    grouped = bool(selected.runtime)
    for name in ('camera_yuy2', 'camera_gray', 'camera_patches', 'camera_small'):
        if robot != 's1' or name not in selected:
            continue
        if name == 'camera_yuy2':
            # The colour frame is one signal on every backend: s1_camera publishes it on Zenoh and
            # lends it to each Native IPC group. Only a Native app outside a group needs the relay
            # (tools/robot_config.py native_command checks that at build time).
            if grouped and name in selected.ingress:
                # A relay would deliver the frame a second time.
                raise ValueError(f'{path}: runtime.ipc_group のアプリには camera_yuy2 が直接届きます。'
                                 'relay.zenoh_to_native から外してください')
        elif name not in selected.ingress:
            raise ValueError(f'{path}: {name} は機体内の中継（relay）を通して届く信号です。io.yaml に'
                             f'  relay: {{zenoh_to_native: [{name}]}}  を書いてください')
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


def sim_only(selected):
    """Selected signals that work only in SIM, sorted.

    endpoint() rewrites their types to std_msgs/String on s1/io/NAME. Only the SIM bridges those
    topics (sim/learning/s1/adapters.py); nothing on the robot does, so a real-robot build must refuse them."""
    return sorted(name for name, value in selected.items() if endpoint(name, *value)['adapter'])


def sim_only_message(names, cli='s1'):
    """The error for a real-robot build that selects sim_only(selected) signals."""
    return (f'{"、".join(names)} は SIM 専用の信号です（実機にはこのメッセージ型をアプリへ届ける中継がありません）。'
            f'実機で動かすには io.yaml でこの行を「# 」でコメントに戻し、{cli} project generate を実行してください。')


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
            ptr = 'ConstSharedPtr' if name == 'camera_yuy2' else 'SharedPtr'
            members += [f'    {typ}::{ptr} {name};', f'    std::shared_ptr<void> sub_{name};']
            setup.append(f'        sub_{name} = node->create_subscription<{typ}>("{topic}", {qos_cpp(selected, name)}, '
                         f'[this]({typ}::{ptr} msg) {{ std::atomic_store(&{name}, msg); }});')
        else:
            members.append(f'    std::shared_ptr<rclcpp::Publisher<{typ}>> {name};')
            setup.append(f'        {name} = node->create_publisher<{typ}>("{topic}", {qos_cpp(selected, name)});')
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
