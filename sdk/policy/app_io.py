"""S1 projects: io.yaml selects the signals, this module writes the code around the user's files.

Same rule as STM32CubeMX: in every file, the text between `USER CODE BEGIN name` and
`USER CODE END name` belongs to the user and survives `s1 project generate`.
Everything else is generated again from io.yaml.
"""
import json
from pathlib import Path
import re

import signal_io

TEMPLATE = Path(__file__).resolve().parent/'s1_app'
# What differs between robots in the generated text: the CLI that regenerates and the node namespace.
# Microduck projects (duck_app_io.py) use the same generator with robot='microduck'.
ROBOTS = {'s1': dict(cli='s1', namespace='SIM は /sim、実機は /s1_シリアル番号'),
          'microduck': dict(cli='duck', namespace='SIM は /sim、実機は /duck_機体 ID')}
GENERATED = ('node.hpp', 'signals.cmake', 'main.cpp', 'app.hpp')
# message packages whose messages contain messages of other packages (all of them are linked)
MESSAGE_DEPENDS = {'nav_msgs': ('geometry_msgs', 'std_msgs'), 'sensor_msgs': ('geometry_msgs', 'std_msgs'),
                   'geometry_msgs': ('std_msgs',), 'visualization_msgs': ('geometry_msgs', 'std_msgs')}
POLICY = 'policy.hpp'
TOKEN = r'[a-z_][a-z0-9_]*'
FIELD = re.compile(rf'({TOKEN})((?:\.{TOKEN})+)(?:\.(\d+|\*))?')  # .* : the whole array (an image)
# Signals whose values the training simulator computes. Other inputs come from env.set().
SIMULATED = ('pose', 'imu', 'joints')
DRIVES = ('velocity', 'cmd_vel', 'wheel_rates')  # move the chassis of the training simulator
TRAIN_OUTPUTS = ('gimbal', 'led_color')          # also simulated in training: gimbal angle and LED colour

MODEL_HELP = '''
# モデル（NN）の入出力。モデルの入力 x と出力 y は、ここに書いた順に並びます。
# 書式は「信号名.メッセージのフィールド」。上で選んだ信号だけ使えます。
#   例  pose.pose.pose.position.x     /odom の位置 x
#       pose.pose.pose.orientation.yaw  姿勢の四元数から求めたヨー角 rad（yaw は SDK が計算）
#       target.x                       /rl/goal の x
#       velocity.linear.x              /rl/cmd_vel の前後速度
#       wheel_rates.data.0             配列は最後に .番号（0 から）
#       camera_yuy2.data.*             配列全体（画像のバイト）。モデルの入力はこの 1 個だけにします
# 学習用 SIM が値を作る入力は pose、imu と joints（ジンバルの 4 と 5）です。ほかの入力は train.py から env.set() で与えます。
#       joints.position.4              /joint_states のジンバルのヨー角 rad（5 はピッチ角）
# 学習用 SIM を動かせる出力は velocity、cmd_vel、wheel_rates（車体。どれか 1 つ）、gimbal、led_color です。
'''


TIMER_HELP = '''
# タイマー。「関数名: 周期 ms」で書きます。アプリのノード（node.hpp）がその周期で関数を呼びます。
# 関数の中身は、app.hpp の同じ名前の USER CODE 区画に書きます。
# 行を増やすとタイマーが増えます（例  slow: 1000）。周期は 1〜60000 ms で、小数も書けます。
'''
# A model app: the first timer runs the model. With model.trigger (default: the first odom or pose input) it runs
# when that input arrives instead, thinned out to the timer's period, and the timer only covers a missing input.
TRIGGER_HELP = ('# 学習済みモデルを使うアプリでは、最初のタイマーの関数がモデルを呼びます。既定では、model.inputs の最初の\n'
                '# odom か pose を受信したときに呼び（周期より短い間隔の受信は間引く）、受信が周期の 1.5 倍より遅れている間だけ\n'
                '# タイマーが呼びます。タイマーだけで呼ぶには model に trigger: timer を書きます（学習には使いません）。\n')
DEFAULT_TIMERS = {'control': 50}  # io.yaml without a timers section, written before timers existed
RESERVED = set('''includes init members now get_logger get_name get_namespace get_clock create_subscription create_publisher
create_wall_timer create_timer declare_parameter get_parameter and auto bool break case catch char class const continue default
delete do double else enum explicit export extern false float for friend goto if inline int long namespace new not operator or
private protected public register return short signed sizeof static struct switch template this throw true try typedef union
unsigned using virtual void volatile while xor'''.split())


USER = re.compile(r'^[ \t]*(?://|#) USER CODE BEGIN (\w+)[ \t]*\n(.*?)^[ \t]*(?://|#) USER CODE END \1[ \t]*$', re.S | re.M)
def note(cli):
    return ('「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。',
            f'{cli} project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。')


NOTE = note('s1')


def keep_user_code(new, old):
    """The generated text with the user's regions of the previous file. Returns (text, lost region names)."""
    saved = {match[1]: match[2] for match in USER.finditer(old)}
    kept = {match[1] for match in USER.finditer(new)}
    text = USER.sub(lambda m: m[0][:m.start(2)-m.start()] + saved.get(m[1], m[2]) + m[0][m.end(2)-m.start():], new)
    return text, sorted(set(saved) - kept)


def project_name(folder):
    """The name to give to project generate: a node folder (PROJECT/NODE) is generated with its project."""
    try:
        spec = json.loads((Path(folder)/'project.json').read_text())
    except (OSError, ValueError):
        spec = None
    project = spec.get('project') if isinstance(spec, dict) else None
    return project if isinstance(project, str) and project else Path(folder).name


def write_generated(folder, files, check, cli='s1'):
    """Write each file and keep its user regions. check=True only tells whether a generate is due."""
    changed = []
    for name, content in files.items():
        path = folder/name
        old = path.read_text() if path.is_file() else None
        if old is not None and USER.search(content) and not USER.search(old):
            # Written before the regions existed, or the markers were deleted.
            if check:
                raise ValueError(f'{name} に USER CODE の区画がありません。{cli} project generate {project_name(folder)} を実行すると、'
                                 f'今の内容を {name}.bak に残して作り直します。')
            (folder/(name + '.bak')).write_text(old)
            print(f'{name} に USER CODE の区画がないため、元の内容を {name}.bak に残して作り直しました。'
                  '自分のコードは .bak から区画の中へ移してください。')
            old = None
        text, lost = keep_user_code(content, old) if old is not None else (content, [])
        if text == old:
            continue
        if check:
            raise ValueError((f'{name} がまだありません。io.yaml を編集してから {cli} project generate {project_name(folder)} を実行してください。'
                              if old is None else
                              f'{name} の自動生成部分が io.yaml か今の SDK のひな形と一致しません（SDK の更新でも起きます）。'
                              f'{cli} project generate {project_name(folder)} を実行してください。'
                              'USER CODE BEGIN から USER CODE END までの間（自分のコード）はそのまま残ります。'))
        if lost:
            (folder/(name + '.bak')).write_text(old)
            print(f'{name}: 区画 {"、".join(lost)} はなくなりました。元の内容は {name}.bak にあります。')
        path.write_text(text)
        changed.append(name)
    return changed


class Field:
    def __init__(self, text, group):
        match = FIELD.fullmatch(text) if isinstance(text, str) else None
        if not match:
            raise ValueError(f'model.{group}: 「信号名.フィールド」の形で書いてください: {text!r}')
        self.text, self.signal = text, match[1]
        self.path = match[2][1:].split('.')
        self.index = None if match[3] in (None, '*') else int(match[3])
        self.whole = match[3] == '*'  # every value of an array field, e.g. camera_yuy2.data.*
        if self.whole and group == 'outputs':
            raise ValueError(f'model.outputs: 配列全体（.*）は入力だけに使えます: {text}')
        self.yaw = self.path[-1] == 'yaw' and len(self.path) > 1 and self.path[-2] == 'orientation'
        if self.yaw and (group == 'outputs' or self.index is not None):
            raise ValueError(f'model.{group}: orientation.yaw は入力だけに使えます: {text}')

    def cpp(self, message):
        """C++ expression of this field in a message object or pointer expression."""
        if self.yaw:
            return f'yaw({message}{".".join(self.path[:-1])})'
        value = message + '.'.join(self.path)
        return value if self.index is None else f'{value}[{self.index}]'


def names(fields):
    """Short, distinct variable names for the starter code, e.g. pose_x and target_y."""
    result = []
    for depth in (1, 2, 9):
        result = ['_'.join([f.signal, *f.path[-depth:]]) + ('' if f.index is None else f'_{f.index}')
                  for f in fields]
        if len(set(result)) == len(result):
            break
    return result


def parse(path, robot='s1'):
    """Return (selected signals, model or None). The model lists Field objects."""
    return parse_all(path, robot)[:2]


def _timers(path, spec, selected, robot='s1'):
    """{function name: period in ms} of the timers section."""
    if spec is None:
        return {}
    catalog = {name for group in signal_io.CATALOG[robot].values() for name in group}
    if not isinstance(spec, dict):
        raise ValueError(f'{path}: timers は「関数名: 周期 ms」の行で書いてください')
    for name, period in spec.items():
        if (not isinstance(name, str) or not re.fullmatch(TOKEN, name) or name.endswith('_') or name in RESERVED
                or name in catalog or name in selected):
            raise ValueError(f'{path}: timers の {name!r} は関数名に使えません。英小文字、数字、_ で、'
                             '信号名や C++ の予約語と重ならない名前にしてください（例 control、slow、report）')
        # node.hpp also has SIGNAL_age_ms(), on_SIGNAL_ and (Microduck) bridge_blocked() as members.
        if name.endswith('_age_ms') or name.startswith('on_') or name == 'bridge_blocked':
            raise ValueError(f'{path}: timers の {name!r} は、node.hpp が自動で作る関数の名前'
                             '（「信号名_age_ms」、「on_」で始まる名前、bridge_blocked）と重なるため使えません。'
                             '別の名前にしてください（例 control、slow、report）')
        if type(period) not in (int, float) or not 1 <= period <= 60000:
            raise ValueError(f'{path}: timers の {name} の周期は 1〜60000 ms の数値で書いてください: {period!r}')
    return dict(spec)


def period_cpp(ms):
    """std::chrono expression of a period."""
    if float(ms).is_integer():
        return f'std::chrono::milliseconds({int(ms)})'
    return f'std::chrono::microseconds({round(ms*1000)})'


def parse_all(path, robot='s1', *, relay_out=None):
    """Return (selected signals, model or None, timers)."""
    data, selected = signal_io.read(path, robot, extra=True, relay_out=relay_out)
    data.pop('robot', None)
    timers = _timers(path, data.pop('timers'), selected, robot) if 'timers' in data else dict(DEFAULT_TIMERS)
    spec = data.pop('model', None)
    if isinstance(spec, str):
        raise ValueError(f'{path}: 旧形式の io.yaml です。{ROBOTS[robot]["cli"]} project new で作り直してください。')
    nested = [key for group in ('inputs', 'outputs') for key in data.pop(group)]
    catalog = signal_io.CATALOG[robot]
    for key in data:
        # A known signal at the top level: its line lost the two spaces of indentation under inputs:/outputs:.
        group = next((g for g in ('inputs', 'outputs') if key in catalog[g]), None)
        if group:
            topic = catalog[group][key][0]
            raise ValueError(f'{path}: {key} は信号名ですが、字下げがありません（行の先頭から書かれています）。'
                             f'信号の行は {group}: の下に空白 2 個を空けて書きます。正しい形:\n'
                             f'{group}:\n  {key}: {topic}')
    unknown = nested + list(data)
    if unknown:
        raise ValueError(f'{path}: 一覧にない信号または設定です: {", ".join(map(str, unknown))}')
    if spec is None:
        return selected, None, timers
    if not isinstance(spec, dict) or set(spec) - {'inputs', 'outputs', 'timeout_ms', 'trigger'}:
        raise ValueError(f'{path}: model には inputs、outputs、timeout_ms、trigger を書きます')
    model = {}
    for group in ('inputs', 'outputs'):
        values = spec.get(group) or []
        if not isinstance(values, list):
            raise ValueError(f'{path}: model.{group} はリストで書いてください')
        model[group] = [Field(value, group) for value in values]
        for field in model[group]:
            if selected.get(field.signal, ('',))[0] != group:
                raise ValueError(f'{path}: model.{group} の {field.text} を使うには、'
                                 f'{group} の {field.signal} の行の「# 」を外してください')
        if len({f.text for f in model[group]}) != len(model[group]):
            raise ValueError(f'{path}: model.{group} に同じフィールドが 2 回あります')
    if any(f.whole for f in model['inputs']) and len(model['inputs']) != 1:
        raise ValueError(f'{path}: 配列全体（.*）を入力にするモデルは、それが model.inputs の 1 個だけです')
    timeouts = spec.get('timeout_ms', {})
    used = {f.signal for f in model['inputs']} | {'default'}
    if not isinstance(timeouts, dict) or any(
            key not in used or type(value) is not int or not 0 < value <= 60000 for key, value in timeouts.items()):
        raise ValueError(f'{path}: model.timeout_ms は「モデルの入力信号: ミリ秒（1〜60000）」で書いてください'
                         '（default はほかの入力すべての既定値）')
    for name in selected.ingress & used:
        if timeouts.get(name, timeouts.get('default', 0)) not in range(1, 501):
            raise ValueError(f'{path}: zenoh_to_native のモデル入力 {name} は model.timeout_ms に '
                             '1〜500 ms の期限を指定してください')
    model['timeout_ms'] = timeouts
    model['trigger'] = _trigger(path, spec.get('trigger'), model['inputs'])
    return selected, model, timers


# Inputs whose arrival runs the model by default (model.trigger): the robot's own position. The first of these
# among model.inputs is the trigger; without one the model runs on the timer alone.
TRIGGERS = ('odom', 'pose')


def _trigger(path, value, inputs):
    """The model input signal whose arrival runs the model (model.trigger), or None for the timer alone."""
    signals = list(dict.fromkeys(f.signal for f in inputs))
    if value is None:
        return next((name for name in signals if name in TRIGGERS), None)
    if value == 'timer':
        return None
    if value not in signals:
        raise ValueError(f'{path}: model.trigger は model.inputs の信号名（' + '、'.join(signals) + '）か timer にしてください')
    return value


def require_model(path, robot='s1'):
    selected, model = parse(path, robot)
    if not model or not model['inputs'] or not model['outputs']:
        raise ValueError(f'{path}: model.inputs と model.outputs に、モデルが使うフィールドを書いてください')
    return selected, model


def describe(model):
    """JSON-serializable record of the model interface."""
    return dict(inputs=[f.text for f in model['inputs']], outputs=[f.text for f in model['outputs']],
                timeout_ms=model['timeout_ms'])


def io_template(training, robot='s1', model_help=None, timers=None):
    """timers: lines under timers: as {name: 'ms  # note'}; DEFAULT_TIMERS when None."""
    text = signal_io.template(robot) + TIMER_HELP
    if training:
        text += TRIGGER_HELP
    text += 'timers:\n' + ''.join(f'  {name}: {ms}\n' for name, ms in (timers or DEFAULT_TIMERS).items())
    if training:
        text += (model_help or MODEL_HELP) + 'model:\n  inputs: []\n  outputs: []\n'
        # On on both robots: a stale or missing input stops the model (S1 had it commented out before).
        limit = S1_INPUT_TIMEOUT_MS if robot == 's1' else DUCK_INPUT_TIMEOUT_MS
        # What policy_header's step() does with a stale input: S1 sends zero each call, Microduck once.
        stale = ('速度 0 を送り続ける' if robot == 's1' else '速度 0 を 1 回送って送信をやめる')
        text += (f'  timeout_ms: {{default: {limit}}}  # どの入力も、これより古いか未受信なら推論せず、'
                 f'{stale}。信号ごとにも書ける（例 '
                 + ('{default: 500, pose: 200}' if robot == 's1' else '{default: 500, odom: 300}') + '）\n')
        text += (f'  # 注意  default は target などの全部の入力に効きます。target を 1 回だけ送る使い方では、{limit} ms より'
                 f'短い間隔（{1000 / limit:g} Hz 以上）で\n'
                 + ('  # 送り続けるか、timeout_ms に信号ごとの期限を書いて default を外します（例 {pose: 200}）\n' if robot == 's1' else
                    '  # 送り続けるか、timeout_ms にその信号だけ長い期限を書きます（例 {default: 500, target: 60000}。60000 ms が上限。\n'
                    f'  # default を外しても、Microduck では書いていない入力の期限は {limit} ms のままです）\n'))
        text += '  # trigger: timer  # モデルを呼ぶきっかけ。既定は最初の odom か pose の受信。timer はタイマーだけで呼ぶ\n'
    return text + IO_FOOTER[robot]


# Optional io.yaml settings, read by signal_io.read (qos, relay, runtime). Comments only.
IO_FOOTER = {
    's1': '''
# ---- 必要なときだけ書く設定。使うときは、ファイルの最後に次の形で書きます（例の行は「名前:」の下に空白 2 個）
# qos:      受信と送信の QoS。既定は depth 1、reliable
#   imu: {depth: 4, reliability: best_effort}  # depth 1〜32、reliability は reliable か best_effort
# relay:    --backend native でビルドしたアプリと機体の間の中継。Zenoh では読まれません
#   zenoh_to_native: [pose, imu]   # 機体 → アプリ。pose、imu、joints、camera_*、ball の標準トピックだけ
#   native_to_zenoh: [cmd_vel]     # アプリ → 機体
# runtime:  同じグループの Native アプリと IPC 領域を共有する（s1 project node add が書きます）
#   ipc_group: myproject           # 英小文字で始まる 32 文字以内
''',
    'microduck': '''
# ---- 必要なときだけ書く設定。使うときは、ファイルの最後に次の形で書きます（例の行は「名前:」の下に空白 2 個）
# qos:      受信と送信の QoS。既定は depth 1、reliable
#   imu: {depth: 4, reliability: best_effort}  # depth 1〜32、reliability は reliable か best_effort
# relay:    上級者向けの Native 方式（--backend native）だけで使う設定です。ユーザーガイドの手順（Zenoh）では書きません
#           （書き方は docs/MD/User/signals.md の 5 章と同じ。Microduck の zenoh_to_native は odom、pose、imu だけ）
'''}


# ---------------------------------------------------------------- C++ for apps

# Microduck: model inputs older than this (ms) stop inference unless io.yaml says otherwise. Five periods of
# the 10 Hz goal topic and 25 odometry frames: a live input never comes near it, a dead one is noticed well
# within a second.
DUCK_INPUT_TIMEOUT_MS = 500
# S1: the SIM goal test (sim/learning/s1/sil.py) requires a zero command within 300 ms after the odometry stops
# (20 Hz), as the robot's driver does; 500 ms fails it, 200 ms (the goal example's pose limit) passes.
S1_INPUT_TIMEOUT_MS = 200


def _ports(selected):
    return {name: signal_io.endpoint(name, *value) for name, value in selected.items()}


def period_ns(ms):
    return f'{round(ms*1e6)}LL'


def trigger_members(name, trigger, ms):
    """Private members of node.hpp that call name() when trigger arrives, at most once per period of ms."""
    return [
        f'    // {name}() を呼ぶ時刻（io.yaml の model.trigger: {trigger}）。',
        f'    // {trigger} を受信するたびに、前に呼んでから周期 {ms:g} ms が過ぎていれば呼びます。受信の間隔の半分を',
        f'    // 見込むので、周期に一番近い受信で呼びます（50 Hz の受信と 100 ms なら 5 回に 1 回、20 Hz と 50 ms なら毎回）。',
        f'    // {trigger} が周期の 1.5 倍より長く届かない間は、タイマーが周期ごとに呼びます（古い入力の扱いは {name}() の中）。',
        f'    rclcpp::TimerBase::SharedPtr {name}_timer_;  // 見張りのタイマー（{ms:g} ms ごと）',
        f'    static constexpr int64_t {name}_period_ns_ = {period_ns(ms)};',
        f'    int64_t {name}_called_ns_ = 0;  // 最後に {name}() を呼んだ時刻',
        f'    int64_t {name}_input_ns_ = 0;   // 最後に {trigger} を受信した時刻',
        f'    int64_t {name}_gap_ns_ = 0;     // {trigger} の受信の間隔（平均。周期を上限にする）',
        f'    void {name}_on_input_() {{',
        f'        const int64_t t = now().nanoseconds();',
        f'        if ({name}_input_ns_) {{',
        f'            const int64_t gap = std::min(t - {name}_input_ns_, {name}_period_ns_);',
        f'            {name}_gap_ns_ = {name}_gap_ns_ ? (3 * {name}_gap_ns_ + gap) / 4 : gap;',
        f'        }}',
        f'        {name}_input_ns_ = t;',
        f'        if (t - {name}_called_ns_ >= {name}_period_ns_ - {name}_gap_ns_ / 2) {{',
        f'            {name}_called_ns_ = t;',
        f'            {name}();',
        f'        }}',
        f'    }}',
        f'    void {name}_on_timer_() {{',
        f'        const int64_t t = now().nanoseconds();',
        f'        if (t - {name}_input_ns_ < {name}_period_ns_ + {name}_period_ns_ / 2) return;  // 受信で呼んでいる',
        f'        {name}_called_ns_ = t;',
        f'        {name}();',
        f'    }}']


def node_header(selected, timers, robot='s1', trigger=None):
    """The app as an ordinary rclcpp node class. Returns (text, link libraries, SIM adapters).

    trigger: an input signal. Its arrival calls the first timer's function (the one that runs the model),
    thinned out to the timer's period; the timer then only calls it while that input is late."""
    ports = _ports(selected)
    first = next(iter(timers), None) if trigger else None
    notes = signal_io.CATALOG[robot]
    cli, namespace = ROBOTS[robot]['cli'], ROBOTS[robot]['namespace']
    includes = {'chrono', 'cmath', 'cstdint', 'memory', 'string', 'rclcpp/rclcpp.hpp'}
    if first:
        includes.add('algorithm')  # std::min

    def when(name, ms):
        if name == first:
            return f'{trigger} を受信したときに呼ばれます（{ms:g} ms ごとに間引く。{trigger} が届かない間は {ms:g} ms ごと）'
        return f'{ms:g} ms ごとに呼ばれます'
    public, private, setup = [], [], []
    if robot == 'microduck':
        includes.add('std_msgs/msg/string.hpp')
        public += ['', '    // duck_bridge が動作指令を止めている理由（microduck/status の motion_blocked）。止めていないときは空。',
                   '    // picked_up、fallen、limp、stale_state、disabled、hold_off、rearm など。status が 1 秒届かないときも空です。',
                   '    std::string bridge_blocked() const {',
                   '        if (bridge_blocked_.empty() || (now().nanoseconds() - bridge_status_ns_) / 1e6 > 1000) return {};',
                   '        return bridge_blocked_;',
                   '    }']
        private += ['    rclcpp::Subscription<std_msgs::msg::String>::SharedPtr bridge_status_sub_;',
                    '    std::string bridge_blocked_;  // 最後の status の motion_blocked',
                    '    int64_t bridge_status_ns_ = 0;']
        setup += ['        // duck_bridge の状態。動作指令を止めている理由を bridge_blocked() で読めるようにします'
                  '（推論アプリでは policy.hpp の step が、止めている間は速度 0 だけを送るのに使います）。',
                  '        bridge_status_sub_ = create_subscription<std_msgs::msg::String>("microduck/status", 1,',
                  '            [this](std_msgs::msg::String::SharedPtr msg) {',
                  '                const std::string key = "\\"motion_blocked\\":\\"";',
                  '                const auto at = msg->data.find(key);',
                  '                const auto end = at == std::string::npos ? at : msg->data.find(\'"\', at + key.size());',
                  '                bridge_blocked_ = end == std::string::npos ? std::string() : msg->data.substr(at + key.size(), end - at - key.size());',
                  '                bridge_status_ns_ = now().nanoseconds();',
                  '            });']
    for name, (group, _, kind) in selected.items():
        port = ports[name]
        typ, topic = port['type'], port['topic']
        includes.add(port['include'])
        json = [f'    // SIM 専用。元の型 {kind} の値を、SIM が JSON 文字列にして s1/io/{name} で中継します。',
                '    // 実機にはこの中継がないため、実機用のビルドでは使えません。'] if port['adapter'] else []
        if group == 'inputs':
            ptr = 'ConstSharedPtr' if name == 'camera_yuy2' else 'SharedPtr'
            public += ['', f'    // 入力 {name}  トピック {topic}  {notes[group][name][2]}', *json,
                       f'    {typ}::{ptr} {name};  // 受信した最新のメッセージ。未受信は nullptr',
                       f'    // 最後に受信してからの時間 ms。未受信は無限大',
                       f'    double {name}_age_ms() const {{ return {name} ? (now().nanoseconds() - {name}_ns_) / 1e6 : INFINITY; }}']
            private += [f'    rclcpp::Subscription<{typ}>::SharedPtr {name}_sub_;',
                        f'    int64_t {name}_ns_ = 0;  // {name} を受信した時刻']
            call = f' {first}_on_input_();' if name == trigger and first else ''
            # Every input can also run code on arrival: on_NAME_ = [this](const auto& msg) { ... };
            includes.add('functional')
            public += [f'    // 受信したときに呼ぶ処理（任意）。init の区画で  on_{name}_ = [this](const auto& msg) {{ ... }};',
                       f'    std::function<void(const {typ}&)> on_{name}_;']
            call += f' if (on_{name}_) on_{name}_(*msg);'
            setup += [f'        {name}_sub_ = create_subscription<{typ}>("{topic}", {signal_io.qos_cpp(selected, name)},',
                      f'            [this]({typ}::{ptr} msg) {{ {name} = msg; {name}_ns_ = now().nanoseconds();{call} }});']
        else:
            public += ['', f'    // 出力 {name}  トピック {topic}  {notes[group][name][2]}', *json,
                       f'    rclcpp::Publisher<{typ}>::SharedPtr {name};  // {name}->publish(msg) で送信']
            setup.append(f'        {name} = create_publisher<{typ}>("{topic}", {signal_io.qos_cpp(selected, name)});')
    lines = [f'// io.yaml から自動生成。信号を変えるときは io.yaml を直して {cli} project generate を実行します。',
             *('// ' + line for line in note(cli)),
             '//', '// このアプリのノードです。LWRCL（rclcpp 互換の API）の Node を継承した、ふつうの ROS 2 ノードです。',
             '//   コンストラクタ  io.yaml で選んだ信号の購読（create_subscription）と配信（create_publisher）を作り、',
             '//                   io.yaml の timers に書いたタイマー（create_wall_timer）を始めます',
             *(f'//   {name}()  {when(name, ms)}。中身は app.hpp に自分で書きます' for name, ms in timers.items()),
             *([] if timers else ['//   タイマーはありません。io.yaml の timers に「関数名: 周期 ms」を書くと増えます']),
             f'// トピック名は相対名なので、名前空間（{namespace}）が前に付きます。',
             '#pragma once', *(f'#include <{h}>' for h in sorted(includes)),
             '// USER CODE BEGIN includes', '// USER CODE END includes', '',
             'class App : public rclcpp::Node {', 'public:',
             '    App(const std::string& name, const std::string& ns) : Node(name, ns) {',
             *setup,
             '        // 自分の初期化（パラメータの宣言、追加の購読や配信など）',
             '        // USER CODE BEGIN init',
             '        // USER CODE END init',
             '        // io.yaml の timers。周期ごとに、同じ名前の関数を呼びます',
             *(f'        {name}_timer_ = create_wall_timer({period_cpp(ms)}, [this] {{ {name}(); }});'
               for name, ms in timers.items() if name != first),
             *([f'        // {first}() は {trigger} を受信したときに呼びます（io.yaml の model.trigger）。タイマーは見張りで、',
                f'        // {trigger} が届かない間だけ {first}() を呼びます',
                f'        {first}_timer_ = create_wall_timer({period_cpp(timers[first])}, [this] {{ {first}_on_timer_(); }});']
               if first else []),
             '    }', '',
             '    // タイマーから呼ばれる自分の処理。中身は app.hpp に書きます。',
             *(f'    void {name}();  // ' + (when(name, ms) if name == first else f'{ms:g} ms ごと')
               for name, ms in timers.items()), *public, '',
             '    // 自分の変数や関数（周期をまたいで覚えておく値など）',
             '    // USER CODE BEGIN members', '    // USER CODE END members', '', 'private:',
             *private,
             *(f'    rclcpp::TimerBase::SharedPtr {name}_timer_;  // {ms:g} ms ごとに {name}() を呼ぶタイマー'
               for name, ms in timers.items() if name != first),
             *(trigger_members(first, trigger, timers[first]) if first else []),
             '};', '']
    libraries = {port['library'] for port in ports.values() if port['library']}
    if robot == 'microduck':
        libraries.add('std_msgs')  # microduck/status
    # a message package also needs the packages of the messages it contains
    for package in tuple(libraries):
        libraries.update(MESSAGE_DEPENDS.get(package, ()))
    libraries = sorted(libraries)
    # packages LWRCL has as headers only: nothing to link there, but ROS 2 has to find them
    headers = sorted({port['type'].split('::')[0] for port in ports.values() if not port['library']})
    adapters = {name: port['adapter'] for name, port in ports.items() if port['adapter']}
    return '\n'.join(lines), (libraries, headers), adapters


def policy_header(selected, model, robot='s1', array_sizes=None):
    """policy.hpp. array_sizes {signal: length} fixes the length of an array output (Microduck cmd_head is 4)."""
    ports = _ports(selected)
    array_sizes = array_sizes or {}
    inputs, outputs = model['inputs'], model['outputs']
    whole = inputs[0].whole if inputs else False  # one input: every value of an array (an image)
    x_type = 'model::Input' if whole else 'float'
    lines = [f'// io.yaml の model から自動生成。このファイルに自分で書く場所はありません。{ROBOTS[robot]["cli"]} project generate のたびに作り直されます。',
             '//', '// 受信したメッセージと、学習済みモデル（model.hpp の model::forward）をつなぐコードです。',
             '// モデルの計算と重みは model.c にあります（学習結果の model.onnx から onnx2c が生成した C のコード）。',
             '//   observe()  受信した値を配列 x に入れる',
             '//   command()  モデルの出力 y をメッセージに入れる',
             '//   publish()  メッセージを送る',
             '//   step()     上の 3 つとモデルの計算を続けて行う。app.hpp のタイマーの関数から呼びます',
             '#pragma once',
             '#include "node.hpp"   // このアプリのノード（io.yaml で選んだ信号）',
             '#include "model.hpp"  // 学習済みモデル。model::forward(x, y)',
             '#include <algorithm>', '#include <cmath>', '',
             'namespace policy {',
             '// モデルの入力 x と出力 y の個数（io.yaml の model.inputs と model.outputs）',
             *([f'// 入力は {inputs[0].text}（配列全体）。個数は model.onnx の入力の形から（model.hpp）',
                'inline constexpr int inputs = model::inputs, outputs = ' + f'{len(outputs)};']
               if whole else [f'inline constexpr int inputs = {len(inputs)}, outputs = {len(outputs)};']),
             'static_assert(inputs == model::inputs && outputs == model::outputs, "model.hpp と io.yaml の model が違います");', '',
             '// 姿勢の四元数からヨー角 rad（反時計回りが正）を求めます。',
             'template<class Q> float yaw(const Q& q) {',
             '    return std::atan2(2*(q.w*q.z + q.x*q.y), 1 - 2*(q.y*q.y + q.z*q.z));',
             '}', '',
             '// 受信した値を model.inputs の順に x へ入れます。',
             *(['// 未受信の入力、timeout_ms より古い入力、配列の大きさがモデルの入力と違うときは false を返します。']
               if whole else ['// 未受信の入力、timeout_ms より古い入力、数値でない値があるときは false を返します。']),
             f'inline bool observe(const App& app, {x_type}* x) {{']
    timeouts = dict(model['timeout_ms'])
    default = timeouts.pop('default', DUCK_INPUT_TIMEOUT_MS if robot == 'microduck' else None)
    for name in dict.fromkeys(f.signal for f in inputs):
        lines.append(f'    if (!app.{name}) return false;  // {name} をまだ受信していない')
        limit = timeouts.get(name, default)
        if limit:
            lines.append(f'    if (app.{name}_age_ms() >= {limit}) return false;  // {name} が古い（timeout_ms）')
    if whole:
        array = f'app.{inputs[0].signal}->' + '.'.join(inputs[0].path)
        lines += [f'    const auto& values = {array};  // {inputs[0].text}',
                  '    if (values.size() != static_cast<size_t>(inputs)) return false;  // 大きさがモデルの入力と違う',
                  '    std::copy(values.begin(), values.end(), x);', '    return true;', '}', '']
    for i, field in enumerate([] if whole else inputs):
        value = field.cpp(f'app.{field.signal}->')
        if field.index is not None:
            array = f'app.{field.signal}->' + '.'.join(field.path)
            value = f'{array}.size() > {field.index} ? float({value}) : NAN'
        lines.append(f'    x[{i}] = {value};  // {field.text}')
    if not whole:
        lines += ['    return std::all_of(x, x + inputs, [](float v) { return std::isfinite(v); });', '}', '']
    lines += ['// モデルの出力 y（model.outputs の順）を入れたメッセージ。',
              'struct Command {']
    targets = list(dict.fromkeys(f.signal for f in outputs))
    lines += [f'    {ports[name]["type"]} {name};' for name in targets]
    lines += ['};', 'inline Command command(const float* y) {', '    Command out;']
    for name in targets:
        for path in dict.fromkeys('.'.join(f.path) for f in outputs if f.signal == name and f.index is not None):
            size = 1 + max(f.index for f in outputs if f.signal == name and '.'.join(f.path) == path)
            lines.append(f'    out.{name}.{path}.resize({max(size, array_sizes.get(name, 0))});')
    for i, field in enumerate(outputs):
        lines.append(f'    out.{field.cpp(field.signal + ".")} = y[{i}];  // {field.text}')
    lines += ['    return out;', '}',
              'inline void publish(App& app, const Command& out) {',
              *(f'    app.{name}->publish(out.{name});' for name in targets), '}', '']
    if robot != 'microduck':
        # ImageMarker.action 0 means "seen": all zeros would announce a ball at pixel (0, 0)
        unseen = [(i, f) for i, f in enumerate(outputs) if f.text == 'ball.action']
        lines += ['// 推論 1 回。入力が揃わない、または出力が数値でないときは 0 を送ります。',
                  'inline void step(App& app) {',
                  *(['    static model::Input x[inputs];  // 画像などの大きな入力は、スタックではなく静的な領域に置きます',
                     '    float y[outputs] = {};'] if whole else ['    float x[inputs], y[outputs] = {};']),
                  '    if (observe(app, x)) {',
                  '        model::forward(x, y);',
                  '        if (!std::all_of(y, y + outputs, [](float v) { return std::isfinite(v); }))',
                  '            std::fill(y, y + outputs, 0.f);',
                  *(['        else',
                     '            unseen = false;',
                     '        started = true;',
                     '    }',
                     '    if (!started) return;  // 最初の入力が届くまでは何も送りません（受け取る側は timeout_ms で「入力なし」と判断します）',
                     *(f'    if (unseen) y[{i}] = 1;  // {f.text}: 0 は「写っている」の意味なので、1（写っていない）を送ります'
                       for i, f in unseen)] if unseen else ['    }']),
                  '    publish(app, command(y));', '}', '}', '']
        if unseen:
            lines.insert(lines.index('    if (observe(app, x)) {'), '    static bool started = false;\n    bool unseen = true;  // モデルの出力がないあいだ')
        return '\n'.join(lines)
    drives = [name for name in targets if name in DRIVES]
    zero = [f'    app.{name}->publish({ports[name]["type"]}{{}});' for name in drives] or ['    (void)app;']
    lines[lines.index('#include <cmath>')] = '#include <cmath>\n#include <iostream>'
    lines += ['// 速度の出力だけに 0 を送ります（頭や口の出力はそのまま）。',
              'inline void stop(App& app) {', *zero, '}', '',
              '// 周期をまたいで覚えておく、送信の状態。',
              'struct Guard {',
              '    bool sending = false;     // 直前の周期で出力を送った',
              '    bool held = false;        // duck_bridge が動作を止めている',
              '    unsigned long errors = 0; // モデルの出力が数値でなかった回数',
              '};',
              'inline Guard& guard() { static Guard g; return g; }', '',
              '// 推論 1 回。duck_bridge の安全規則と協調します。',
              '//   duck_bridge が動作を止めている（status.motion_blocked）  速度 0 だけを送り、解除を待つ。',
              '//       0 は duck_bridge が受け流し、止めた後の再開の合図（rearm）にもなります',
              '//   入力が未受信か timeout_ms より古い  速度 0 を 1 回だけ送り、その後は送らない',
              '//       古い値で歩き続けず、ほかのノードが指令を出せるように送り元の権利を手放します',
              '//   モデルの出力が数値でない  0 を送り、回数を数えて知らせる',
              'inline void step(App& app) {',
              '    Guard& g = guard();',
              '    const std::string blocked = app.bridge_blocked();',
              '    if (!blocked.empty()) {',
              '        if (!g.held) std::cerr << "duck_bridge が動作を止めています（" << blocked << "）。速度 0 を送って再開を待ちます\\n";',
              '        g.held = true;',
              '        g.sending = true;',
              '        stop(app);',
              '        return;',
              '    }',
              '    if (g.held) std::cerr << "duck_bridge が動作を許可しました。推論を再開します\\n";',
              '    g.held = false;',
              '    float x[inputs], y[outputs] = {};',
              '    if (!observe(app, x)) {',
              '        if (g.sending) stop(app);  // 1 回だけ',
              '        g.sending = false;',
              '        return;',
              '    }',
              '    model::forward(x, y);',
              '    if (!std::all_of(y, y + outputs, [](float v) { return std::isfinite(v); })) {',
              '        std::fill(y, y + outputs, 0.f);',
              '        if (++g.errors == 1 || g.errors % 100 == 0)',
              '            std::cerr << "モデルの出力が数値ではありません（" << g.errors << " 回目）。0 を送ります\\n";',
              '    }',
              '    publish(app, command(y));',
              '    g.sending = true;', '}', '}', '']
    return '\n'.join(lines)


def timer_starter(selected, ports, robot='s1', used=()):
    """Commented-out example code for the region of a new timer: at most 8 comment lines."""
    cli = ROBOTS[robot]['cli']
    lines = ['    // 例。行頭の // を外すと動きます（この例は、区画ができたときに 1 回だけ入ります。消してかまいません）']
    drive = next((name for name in ('cmd_vel', 'velocity', 'sdk_velocity')
                  if selected.get(name, ('',))[0] == 'outputs' and name not in used), None)
    if drive:
        typ = ports[drive]['type']
        # S1: robot/s1/bench_drive.hpp stops the wheels 200 ms after the last command.
        # Microduck: duck_bridge sends one zero move when cmd_vel stops for 0.3 s (sim/learning/microduck/control.py).
        note = ('実機では、指令が約 200 ms 届かないと車輪が自分で止まります' if robot == 's1' and drive == 'cmd_vel'
                else '指令が約 300 ms 届かないと、duck_bridge が速度 0 を送ります' if drive == 'velocity' and robot != 's1'
                else 'すべて 0 の速度は停止です')
        lines += [f'    // {typ} stop;  // 値はすべて 0（停止）。前に進むなら stop.linear.x = 0.05;',
                  f'    // {drive}->publish(stop);  // {note}']
    lines.append(f'    // RCLCPP_INFO_THROTTLE(get_logger(), *get_clock(), 1000, "動いています");'
                 f'  // 1 秒に 1 回だけ表示。{cli} project logs プロジェクト名 で見る')
    return lines


def app_header(selected, model, timers, robot='s1', trigger=None):
    """app.hpp. One function per timer of io.yaml. Their bodies and the includes are user regions."""
    ports = _ports(selected)
    cli = ROBOTS[robot]['cli']
    used = {f.signal for group in ('inputs', 'outputs') for f in model[group]} if model else set()
    lines = ['// 自分の処理を書くファイルです。', *('// ' + line for line in note(cli)),
             '#pragma once',
             f'#include "{POLICY}"  // モデルの呼び出し。node.hpp（このアプリのノード App）も含みます' if model
             else '#include "node.hpp"  // io.yaml から生成された、このアプリのノード App',
             '// USER CODE BEGIN includes', '// USER CODE END includes', '',
             '// io.yaml で選んだ信号。App のメンバーなので、下の関数の中で名前をそのまま使えます。']
    if not selected:
        lines.append(f'//   まだありません。io.yaml で信号を選んで {cli} project generate を実行すると、ここに一覧が入ります。')
    for name, (group, _, _) in selected.items():
        typ = ports[name]['type'] + ('（SIM 専用。中身は JSON 文字列）' if ports[name]['adapter'] else '')
        role = '  ※モデルが使用' if name in used else ''
        if group == 'inputs':
            lines += [f'//   入力 {name}  {typ}{role}',
                      f'//     if ({name} && {name}_age_ms() < 200) {{ ... }}  // 受信済みで 200 ms 以内。未受信の {name} は nullptr']
        else:
            lines += [f'//   出力 {name}  {typ}{role}',
                      f'//     {typ} msg;  {name}->publish(msg);  // publish したときだけ送信']
    body = []
    if model:
        whole = bool(model['inputs']) and model['inputs'][0].whole
        lines += ['// モデルの出力を加工してから送るときは、policy::step(*this); を次の形に置き換えます。',
                  *(['//   static model::Input x[policy::inputs];  // 画像などの大きな入力は静的な領域に',
                     '//   float y[policy::outputs] = {};'] if whole else
                    ['//   float x[policy::inputs], y[policy::outputs] = {};']),
                  '//   if (policy::observe(*this, x)) model::forward(x, y);',
                  '//   y[0] = std::clamp(y[0], -0.05f, 0.05f);',
                  '//   policy::publish(*this, policy::command(y));']
        body = ['    policy::step(*this);  // 入力を読む → 学習済みモデル → 出力を送信']
    if not timers:
        lines += ['', f'// タイマーはありません。io.yaml の timers に「関数名: 周期 ms」を書いて {cli} project generate を実行すると、',
                  '// ここにその関数ができます。']
    for name, ms in timers.items():
        when = (f'{trigger} を受信したときに呼ばれます（io.yaml の model.trigger。{ms:g} ms ごとに間引き、{trigger} が届かない間は'
                f'\n// io.yaml の timers の {name} の周期 {ms:g} ms ごと）。' if trigger and name == next(iter(timers))
                else f'{ms:g} ms ごとに呼ばれます（io.yaml の timers の {name}）。')
        # A region that already exists keeps the user's text (keep_user_code): the starter is only in new regions.
        lines += ['', f'// {when}', f'inline void App::{name}() {{',
                  f'    // USER CODE BEGIN {name}', *(body or timer_starter(selected, ports, robot, used)),
                  f'    // USER CODE END {name}', '}']
        body = []  # the model runs in the first timer
        used = set(used) | set(selected)  # the speed example only in the first timer
    return '\n'.join(lines) + '\n'


def generate_app(folder, check=False, robot='s1', template=TEMPLATE, extra=None, array_sizes=None):
    """Regenerate the code of an app from io.yaml, keeping user regions. check=True only compares.

    extra: more generated files {name: text} (Microduck adds its self-test)."""
    selected, model, timers = parse_all(folder/'io.yaml', robot)
    inference = (folder/'model.hpp').exists()
    if inference and not model:
        raise ValueError(f'{folder/"io.yaml"}: 学習済みモデルの model: がありません')
    if inference and not timers:
        raise ValueError(f'{folder/"io.yaml"}: モデルを呼ぶタイマーがありません。timers に 1 行書いてください（例 control: 50）')
    files, (libraries, headers), adapters = _app_files(folder, selected, model, timers, inference, robot, template, extra,
                                                       array_sizes, model['trigger'] if inference else None)
    legacy = False
    try:
        changed = write_generated(folder, files, check, ROBOTS[robot]['cli'])
    except ValueError:
        # An app generated before model.trigger existed: the model runs on its timer alone. It still builds
        # as it is; `{cli} project migrate` or `{cli} project generate` brings the trigger (user regions stay).
        if not (check and inference and model['trigger']):
            raise
        old = _app_files(folder, selected, model, timers, inference, robot, template, extra, array_sizes, None)[0]
        try:
            changed = write_generated(folder, old, check, ROBOTS[robot]['cli'])
        except ValueError:
            write_generated(folder, files, check, ROBOTS[robot]['cli'])  # the message for the current template
            raise
        legacy = True
    # sim_only: signals that reach the app only in SIM (signal_io.sim_only). A real-robot build must refuse them.
    return dict(adapters=adapters, sim_only=signal_io.sim_only(selected),
                model=model if inference else None, changed=changed, timers=timers,
                trigger=None if legacy or not inference else model['trigger'], timer_only_template=legacy,
                signal_topics=[topic for _, topic, _ in selected.values()],
                topics={name: topic for name, (_, topic, _) in selected.items()})


def migrate_trigger(folder, generate, cli, dry_run=False, out=print):
    """project migrate: an app whose model still runs on its timer alone gets the model.trigger node.

    generate(folder, check) is the robot's generate_app. Only generated text changes; the user regions stay."""
    try:
        info = generate(folder, check=True)
    except ValueError as error:
        out(f'{error}')
        return False
    if not info['timer_only_template']:
        return True
    trigger, (name, ms) = info['model']['trigger'], next(iter(info['timers'].items()))
    if dry_run:
        out(f'node.hpp と app.hpp: {name}() を {trigger} の受信で呼ぶひな形に更新します（今はタイマーだけで {ms:g} ms ごと）。'
            '自分のコード（USER CODE の区画）はそのまま残ります。')
        return False
    changed = generate(folder, check=False)['changed']
    out(f'{" と ".join(changed)} を更新しました。{name}() は {trigger} を受信したときに呼ばれます（{ms:g} ms ごとに間引き、'
        f'{trigger} が届かない間はタイマーが呼ぶ）。タイマーだけに戻すには io.yaml の model に trigger: timer を書いて '
        f'{cli} project generate {folder.name} を実行します。')
    return True


def _runtime_cmake(runtime):
    """signals.cmake lines of io.yaml runtime. Nothing without it, so earlier projects stay as generated."""
    if not runtime:
        return ''
    return ('# io.yaml の runtime（同じグループの Native アプリと共有する IPC 領域）\n'
            f'set(ROBOT_IPC_GROUP {runtime["ipc_group"]})\n')


# The ROS 2 (real rclcpp) build of an app: the packages the sources #include (<PKG/msg|srv|action/...>) are found
# too, as sdk/cmake/MessagePackages.cmake links them in the SDK's LWRCL builds. Only the ROS 2 branch of the
# template CMakeLists.txt reads ROBOT_ROS2_PACKAGES. A package whose header is in the project folder is skipped.
ROS2_INCLUDE_SCAN = r"""# ソースが #include するメッセージパッケージ（<パッケージ/msg|srv|action/…>）も、ROS 2 でのビルドで探します
# （SDK の LWRCL のビルドでは sdk/cmake/MessagePackages.cmake が同じパッケージを自動でリンクします）
file(GLOB_RECURSE robot_sources_ LIST_DIRECTORIES false RELATIVE "${CMAKE_CURRENT_LIST_DIR}"
     "${CMAKE_CURRENT_LIST_DIR}/*.hpp" "${CMAKE_CURRENT_LIST_DIR}/*.h" "${CMAKE_CURRENT_LIST_DIR}/*.cpp" "${CMAKE_CURRENT_LIST_DIR}/*.cc")
foreach(robot_source_ IN LISTS robot_sources_)
  if(robot_source_ MATCHES "(^|/)(build|install|log|CMakeFiles|[.][^/]*)/")
    continue()
  endif()
  file(STRINGS "${CMAKE_CURRENT_LIST_DIR}/${robot_source_}" robot_lines_
       REGEX "^[ \t]*#[ \t]*include[ \t]*[<\"][A-Za-z0-9_]+/(msg|srv|action)/")
  foreach(robot_line_ IN LISTS robot_lines_)
    if(robot_line_ MATCHES "[<\"](([A-Za-z0-9_]+)/(msg|srv|action)/[^>\"]*)"
       AND NOT EXISTS "${CMAKE_CURRENT_LIST_DIR}/${CMAKE_MATCH_1}" AND NOT CMAKE_MATCH_2 IN_LIST ROBOT_SIGNAL_LIBS)
      list(APPEND ROBOT_ROS2_PACKAGES ${CMAKE_MATCH_2})
    endif()
  endforeach()
endforeach()
list(REMOVE_DUPLICATES ROBOT_ROS2_PACKAGES)
"""


def _app_files(folder, selected, model, timers, inference, robot, template, extra, array_sizes, trigger):
    """The generated files of an app {name: text}, the libraries and the SIM adapters."""
    node, (libraries, headers), adapters = node_header(selected, timers, robot, trigger)
    files = {'node.hpp': node,
             'signals.cmake': '# io.yaml から自動生成。CMakeLists.txt が読み込みます。\n'
                              '# io.yaml で選んだ信号のメッセージパッケージ\n'
                              'set(ROBOT_SIGNAL_LIBS ' + ' '.join(libraries) + ')\n'
                              '# ROS 2 でビルドするときにだけ探すパッケージ（LWRCL では SDK のヘッダーだけで足ります）\n'
                              'set(ROBOT_ROS2_PACKAGES ' + ' '.join(headers) + ')\n'
                              + ROS2_INCLUDE_SCAN +
                              '# 学習済みモデルの C のコード（推論アプリだけ）\n'
                              'set(ROBOT_MODEL_SOURCES ' + ('model.c' if inference else '') + ')\n'
                              + _runtime_cmake(getattr(selected, 'runtime', {})),
             'main.cpp': (template/'main.cpp').read_text(),
             'app.hpp': app_header(selected, model if inference else None, timers, robot, trigger)}
    if inference:
        files[POLICY] = policy_header(selected, model, robot, array_sizes)
    if extra:
        files.update(extra(selected, model if inference else None, timers))
    return files, (libraries, headers), adapters


# ------------------------------------------------- CMakeLists.txt of apps

CMAKE = 'CMakeLists.txt'
CMAKE_VERSION = 3  # the number on the first line of s1_app/CMakeLists.txt
CMAKE_MARK = re.compile(r'^# s1-app-template (\d+)\b.*$', re.M)
# Templates copied into projects before the version line existed, by SHA-256 (from git history).
#   1  72d4f16  the ROS 2 build looked only for ROBOT_SIGNAL_LIBS, not robomaster_msgs (GimbalCommand)
#   2  b2175a6  same text as version 2, without the version line
# and byte-identical copies of earlier versioned templates:
#   2  the version-2 template with its version line (linked RobotSDK::lwrcl, the older name of RobotSDK::rclcpp)
CMAKE_KNOWN = {'32c18fd1cb71ec802c1bd9c8abb0559fdc32284ee3ac41caffaf1a66781a1723': 1,
               '3450359d8a3a42d5d7464e5786ebec7d1b4cadead35be0a23444df9135be4ee1': 2,
               '3f53e8380e8cc38f7df182f31fcf1a3e7c750d74ee3c3e73b71adcd0128b15b2': 2}
# Edits that bring a user-edited file from version n-1 to n, as (old text, new text, required).
# An optional edit (a comment) is skipped when the user changed those lines.
CMAKE_STEPS = {2: [('#   ROBOT_SIGNAL_LIBS      io.yaml で選んだ信号のメッセージパッケージ\n'
                    '#   ROBOT_MODEL_SOURCES',
                    '#   ROBOT_SIGNAL_LIBS      io.yaml で選んだ信号のメッセージパッケージ\n'
                    '#   ROBOT_ROS2_PACKAGES    そのうち、ROS 2 でビルドするときにだけ探すパッケージ（robomaster_msgs）\n'
                    '#   ROBOT_MODEL_SOURCES', False),
                   ('foreach(package ${ROBOT_SIGNAL_LIBS})', 'foreach(package ${ROBOT_SIGNAL_LIBS} ${ROBOT_ROS2_PACKAGES})',
                    True)],
               # 3: the target users link is RobotSDK::rclcpp. RobotSDK::lwrcl is the same target, so optional.
               3: [('RobotSDK::lwrcl', 'RobotSDK::rclcpp', False)]}
CMAKE_REQUIRED = {2: '${ROBOT_ROS2_PACKAGES}'}  # text a file of that version must contain


def cmake_template():
    return (TEMPLATE/CMAKE).read_text()


def _digest(text):
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()


def cmake_version(text):
    """Template version of a CMakeLists.txt: the version line, else a guess from its content (None: not ours)."""
    mark = CMAKE_MARK.search(text)
    if mark:
        return int(mark[1])
    if _digest(text) in CMAKE_KNOWN:
        return CMAKE_KNOWN[_digest(text)]
    if 'ROBOT_SIGNAL_LIBS' not in text:
        return None
    return 2 if CMAKE_REQUIRED[2] in text else 1


def cmake_state(folder):
    """What to do with the CMakeLists.txt of an app. Returns (state, version, new text or None).

    current   up to date (possibly edited by the user): nothing to do
    missing   no file: write the template
    template  byte-identical to an older template: replace it, nothing of the user is lost
    patch     an older template with the user's edits: the version steps apply, the edits stay
    manual    the steps do not apply (the lines they change were edited): only --replace, with a backup
    """
    path = folder/CMAKE
    if not path.is_file():
        return 'missing', None, cmake_template()
    text = path.read_text()
    version = cmake_version(text)
    if text == cmake_template() or (CMAKE_MARK.search(text) and version >= CMAKE_VERSION):
        return 'current', version, None
    if _digest(text) in CMAKE_KNOWN:
        return 'template', version, cmake_template()
    new = text
    for step in range((version or 1) + 1, CMAKE_VERSION + 1):
        for old, replacement, required in CMAKE_STEPS.get(step, ()):
            if replacement in new:
                continue
            if new.count(old) == 1:
                new = new.replace(old, replacement)
            elif required:
                return 'manual', version, None
    if any(required not in new for required in CMAKE_REQUIRED.values()):
        return 'manual', version, None
    if CMAKE_MARK.search(new):
        new = re.sub(r'^(# s1-app-template )\d+', rf'\g<1>{CMAKE_VERSION}', new, count=1, flags=re.M)
    else:
        new = CMAKE_MARK.search(cmake_template())[0] + '\n' + new
    return 'patch', version, new


def backup(path):
    """Copy a file to a .bak name that does not exist yet. Returns the backup path."""
    target = path.with_name(path.name + '.bak')
    number = 1
    while target.exists():
        number += 1
        target = path.with_name(f'{path.name}.bak{number}')
    target.write_bytes(path.read_bytes())
    return target


def describe_version(version):
    return f'版 {version}' if version else '版が分からない形'


def migrate_cmake(folder, replace=False, dry_run=False, out=print):
    """s1 project migrate: bring CMakeLists.txt to the current template. Returns True when it is current afterwards."""
    import difflib
    state, version, new = cmake_state(folder)
    path = folder/CMAKE
    current = describe_version(CMAKE_VERSION)
    if state == 'current':
        out(f'{path} は最新のひな形（{current}）です。変更はありません。')
        return True
    if state == 'manual' and not replace:
        out(f'{path} は古いひな形（{describe_version(version)}）をもとに編集されていて、更新する行も書き換えられているため、'
            '自動では直せません。\n'
            f'  方法 1  ROS 2 用の foreach の行を  foreach(package ${{ROBOT_SIGNAL_LIBS}} ${{ROBOT_ROS2_PACKAGES}})  に直し、'
            f'1 行目に  # s1-app-template {CMAKE_VERSION}  を書く\n'
            f'  方法 2  s1 project migrate {folder.name} --replace  （今のファイルを .bak に残して、新しいひな形に置き換える。'
            '自分の変更は .bak から移す）')
        return False
    if state == 'manual':
        new = cmake_template()
    old = path.read_text() if path.is_file() else ''
    diff = ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f'{CMAKE}（今）', f'{CMAKE}（更新後）'))
    if dry_run:
        out(diff.rstrip('\n') or '変更はありません。')
        out(f'（--dry-run なので書き込んでいません。更新するには s1 project migrate {folder.name}'
            + (' --replace' if state == 'manual' else '') + '）')
        return False
    saved = backup(path) if path.is_file() else None
    path.write_text(new)
    reason = {'missing': 'がなかったので、ひな形を書きました',
              'template': (f'は SDK の古いひな形（{describe_version(version)}）のままだったので、新しいひな形（{current}）に置き換えました'
                           if version != CMAKE_VERSION else
                           f'は版の行がない SDK のひな形のままだったので、版の行のあるひな形（{current}）に置き換えました'),
              'patch': f'を新しいひな形（{current}）に合わせて更新しました。自分で書き足した部分はそのまま残しています',
              'manual': f'を新しいひな形（{current}）に置き換えました。自分の変更は .bak から移してください'}[state]
    out(f'{path} {reason}。' + (f'元の内容は {saved.name} にあります。' if saved else ''))
    if state in ('patch', 'manual'):
        out(diff.rstrip('\n'))
    return True


def check_cmake(folder, command, out=print):
    """At build, generate and new --from: update a file nobody edited, tell about an edited one.

    Only a byte-identical older template (or a missing file) is written. An edited file is never changed here."""
    state, version, _ = cmake_state(folder)
    if state in ('missing', 'template'):
        return migrate_cmake(folder, out=out)
    if state == 'current':
        return True
    if version is not None and version >= 2 and version != CMAKE_VERSION:
        # Versions 2.. differ only by optional edits (a renamed target that still exists): builds as before.
        out(f'メモ: {folder/CMAKE} は少し前のひな形（{describe_version(version)}）です。このままビルドできます。'
            f's1 project migrate {folder.name} で最新（{describe_version(CMAKE_VERSION)}）にできます。')
        return True
    if version == CMAKE_VERSION:
        out(f'メモ: {folder/CMAKE} にひな形の版の行がありません（内容は最新の{describe_version(CMAKE_VERSION)}と同じ働きです）。'
            f's1 project migrate {folder.name} で 1 行目に版を書き込めます。')
        return True
    out(f'警告: {folder/CMAKE} は古いひな形（{describe_version(version)}）をもとにしています。'
        f'{command} はこのまま続けますが、ROS 2（colcon build）では robomaster_msgs を探さないため、'
        'ジンバル（GimbalCommand）を使うコードがビルドできません。\n'
        f'  s1 project migrate {folder.name}  で更新してください' +
        ('（自分の変更は残し、元のファイルは .bak に保存します。先に内容を見るには --dry-run）。' if state == 'patch' else
         '（更新する行が書き換えられているため、直し方を表示します）。'))
    return False


# ------------------------------------------------------- starters for training

TRAIN_HELP = """学習の方法を書くファイル。課題、報酬、重みの探し方をここで決めます。

用語
  観測      モデルの入力 x。x = envs.observe() で読みます（io.yaml の model.inputs の順）
  行動      モデルの出力 y。envs.act(y) で機体に与えます（io.yaml の model.outputs の順）
  報酬      1 ステップごとの「よさ」の点数。reward() に自分で書きます。合計が大きいモデルほど良いモデルです
  試行（エピソード）  車体を開始位置に置き（envs.reset）、時間切れか壁に当たるまで動かす 1 回分
  合格基準  training.json の pass。evaluate() が返す値の下限と上限で、満たさないと s1 train がエラーで終わります
このひな形の search() は交差エントロピー法です。重みを少しずつ変えた候補を試し、成績が上位の候補を残します
（勾配は使いません）。目標点へ向かう課題なら、強化学習の PPO を使うサンプルを
s1 project new NAME --training --algorithm ppo で作れます。

s1 train NAME が train(run) を呼びます。train(run) は学習した Model（model.py）を返します。
SDK はそれを model.onnx に書き出して保存します。
evaluate(model, run) を書くと、戻り値（dict）が manifest.json の evaluation に記録されます。
  run.envs()            選んだ物理シミュレーター（training.json の engine）の車体を、並列数ぶん同時に進める環境
  run.envs('planar')    軽い平面シミュレーターの環境。速いので最初の学習に向きます
  run.parallel          並列数（training.json の parallel、または s1 train --parallel N）
  run.device            'cpu' か 'gpu'。実際に使う装置（device が auto のときは SDK が速いほうを選び、gpu でも GPU が使えない環境では 'cpu'）
  run.torch_device      モデルを置く torch.device。Model().to(run.torch_device) のように使います
  run.seed              乱数の初期値
  run.physics_generations  training.json の値。物理シミュレーターで学習する世代数に使います
  run.log(...)          metrics.jsonl に 1 行記録
  run.randomize(...)    観測ノイズ、指令の遅れ、摩擦、質量、駆動力のばらつきを与える（既定はなし。training.json の randomize でも指定可）
  run.envs(tensors=True)  値を numpy の代わりに run.torch_device 上の torch.Tensor で受け渡す環境
  run.envs('mujoco', world='ball')  赤い球が 1 個ある世界（s1 sim --world ball と同じ）。モデルの入力が camera_yuy2.data.* のとき、
                        envs.observe() が MuJoCo で描画したカメラ画像になります（world は ball、ball-court、ball-dark、ball-panels）
envs の使い方。値はどれも、車体ごとに 1 行の配列です（envs.count 行）
  envs.count            車体の数
  envs.reset(x, y, yaw) 試行を始める位置 m と向き rad。数値 1 個か、長さ envs.count の配列
  envs.set('target', x=..., y=...)  学習用 SIM が作らない入力（pose、imu、joints 以外）を与える
  envs.ball(x, y)       world を指定した環境で、球を床の上の x、y m に置く。envs.reset() のあとに呼びます
  envs.ball_x、envs.ball_y  置いた球の位置 m。報酬に使えます
  envs.marker()         球がカメラにどう写っているか。形 (envs.count, 4)。列は ball の action（0 で写っている、1 で写っていない）、
                        position.x、position.y（中心 px。画像は 640×360）、scale（直径 px）。球を検出するモデルの正解に使えます。
                        モデルの入力に ball.action などを選ぶと、同じ値が envs.observe() に入ります（world を指定した環境だけ）
  envs.observe()        モデルの入力 x。形 (envs.count, 入力数)（numpy の float32。io.yaml の model.inputs の順）
  envs.act(y)           モデルの出力 y（形 (envs.count, 出力数)）を機体に与える
  envs.step(dt)         全部の車体を dt 秒進める
  envs.stop()           停止指令
  envs.x、envs.y、envs.yaw  車体の位置 m と向き rad（長さ envs.count の配列）。報酬に使えます
  envs.contact          このステップで壁に当たった車体が True の配列
  envs.gimbal_yaw、envs.gimbal_pitch  ジンバルの角度 rad（車体に対して。左と下が正）。出力に gimbal があるとき動きます
  envs.led              LED の色。形 (envs.count, 3) の r、g、b（0〜1）。出力に led_color があるとき変わります
車体を 1 台だけ動かす run.env() もあります（env.reset、env.observe、env.act、env.step、env.sim.x など。値は 1 台ぶん）。
"""


# The headers of train.py and model.py in the goal-following example: the SDK trains (sim/learning/s1/ppo_isaac.py),
# the user changes task.py, reward.py and the constants that ppo_task.checked_actor accepts.
GOAL_AGENT_HELP = """学習の方法を書くファイル。目標点へ向かう課題のサンプルです（s1 project new NAME --training --algorithm ppo）。

このサンプルでは、学習の処理は SDK が行います（train() から呼ぶ ppo_isaac.py）。自分で変えるのは次のファイルです。
  task.py    目標点の出し方（targets）、試行（エピソード）を終える条件（terminated）、試行の長さ（HORIZON）
  reward.py  報酬（reward）。1 ステップごとの「よさ」の点数で、その合計が大きくなるようにモデルを学習します
  model.py   区画 definitions の HIDDEN、SPEED、TOLERANCE、SCALE だけ（ほかを変えると s1 train が止まります）
用語
  観測      モデルの入力。自分の位置 x、y、向き yaw と、目標点の x、y（io.yaml の model.inputs）
  行動      モデルの出力。前後と左右の速度 m/s（io.yaml の model.outputs）
  試行（エピソード）  目標点を 1 つ決めて、着くか時間切れになるまで動かす 1 回分
  学習方法  project.json の algorithm。ppo と sac は試行を繰り返して報酬の合計が増える向きに重みを直す強化学習、
            bc は教師データ（demonstrations.npz）の動きをまねる学習です
  合格基準  training.json の pass。evaluate() が返す値の下限と上限で、満たさないと s1 train がエラーで終わります
training.json の engine（isaac か mujoco）で物理シミュレーターを、iterations で学習の回数を選びます。
s1 train NAME が train(run) を呼び、学習した Model を model.onnx に書き出して保存します。
evaluate(model, run) の戻り値（決まった条件で試した成績）は manifest.json の evaluation に記録されます。
"""
GOAL_AGENT_MODEL = (
    'このサンプル（目標点へ向かう課題）での決まり',
    '  ・区画 layers と compute は変えないでください。学習中も SDK が同じ計算（特徴量の作り方と速度への変換）をするため、',
    '    変えると s1 train が「Model.forward と PPO の特徴量・速度変換が一致しません」で止まります',
    '  ・変えてよいのは区画 definitions の次の値だけです',
    '      HIDDEN     隠れ層の大きさ（例 (64,) や (128, 64)）',
    '      SPEED      各軸の速度の上限 m/s。0 より大きく 0.1 以下',
    '      TOLERANCE  目標からこの距離 m 以内なら止まる。0 より大きく 0.1 未満',
    '      SCALE      目標までの距離をこの値 m 以上で割って正規化する。0 より大きい値',
)


TRAIN_BODY = """    torch.manual_seed(run.seed)  # 同じ seed なら最初の重みも同じ（学習をやり直しても同じ結果）
    model = Model().to(run.torch_device)  # GPU が使える環境では GPU に置く
    rng = np.random.default_rng(run.seed)
    search(run, model, run.envs('planar'), generations=20, population=24, sigma=0.6, rng=rng)
    if run.engine != 'planar':  # 物理シミュレーターで仕上げる
        search(run, model, run.envs(), run.physics_generations, population=8, sigma=0.1, rng=rng)
    return model"""


def training_input_width(model):
    """YUY2 の 1 フレームは 2 画素で 4 バイト。ほかの入力はフィールドごとに 1 値です。"""
    if len(model['inputs']) == 1 and model['inputs'][0].text == 'camera_yuy2.data.*':
        return 360 * 1280
    return len(model['inputs'])


def model_starters(model, cli='s1', help_text=None, body=None, template=TEMPLATE, robot_word='車体', model_note=()):
    """model.py and train.py. Names and signatures the SDK relies on are generated, the rest are user regions.

    model_note: more lines for the docstring of model.py (the rules of the goal-following example)."""
    help_text, body, notes = help_text or TRAIN_HELP, body or TRAIN_BODY, note(cli)
    xs, ys = names(model['inputs']), names(model['outputs'])
    width = training_input_width(model)
    image = width != len(xs)
    listing = [f'x[:, {i}] {f.text}  変数 {name}' for i, (f, name) in enumerate(zip(model['inputs'], xs))]
    listing += [f'y[:, {i}] {f.text}  変数 {name}' for i, (f, name) in enumerate(zip(model['outputs'], ys))]
    if image:
        listing[0] = 'x 全体  camera_yuy2.data.*  変数 camera_yuy2_data（YUY2 の各バイトを float32 に変換）'
    quote = '"' * 3
    py = [quote + 'モデルを書くファイル。PyTorch の torch.nn.Module として書きます。', *notes, '',
          '入力と出力の並び（io.yaml の model から自動生成）',
          *('  ' + line for line in listing),
          '自分で書く区画',
          '  definitions  import、定数、補助の関数',
          '  layers       層（学習する重み）を作る処理',
          '  compute      入力の変数から、出力の変数を計算する処理。前処理と後処理もここに書きます',
          '',
          'C++ を自分で書く必要はありません。学習が終わると SDK がこのモデルを model.onnx に書き出し、',
          f'推論アプリを作るとき（{cli} project new APP --from 学習名）に onnx2c が C のコードへ変換します。',
          '制約',
          '  ・compute に書いた計算が、そのままロボットで動きます。ONNX と onnx2c が扱える演算だけを使います',
          '    （Linear、tanh、relu、sigmoid、sin、cos、atan2、sqrt、abs、exp、clamp、where、stack、cat など）',
          '  ・テンソルの値による if は使えません。ONNX には 1 回実行したときの計算だけが記録されます。分岐は torch.where で書きます',
          '  ・前回の出力などを覚えておくモデル（RNN など）は書けません。入力だけから出力が決まる計算にします',
          *model_note,
          quote,
          'import torch',
          '# USER CODE BEGIN definitions',
          '# USER CODE END definitions', '', '',
          'class Model(torch.nn.Module):',
          '    def __init__(self):',
          '        super().__init__()',
          '        # USER CODE BEGIN layers',
          '        # TODO 層を作る。例  self.hidden = torch.nn.Linear(2, 8)',
          '        # USER CODE END layers', '',
          '    def forward(self, x):',
          '        ' + quote + f'入力 x は形 (N, {width}) のテンソル。形 (N, {len(ys)}) のテンソルを返します。N は同時に計算する{robot_word}の数（ロボットでは 1）。' + quote,
          *(['        camera_yuy2_data = x'] if image else [f'        {name} = x[:, {i}]' for i, name in enumerate(xs)]),
          *(f'        {name} = torch.zeros_like(x[:, 0])' for name in ys),
          '        # USER CODE BEGIN compute',
          '        # TODO ここにモデルを書く。結果を出力の変数（' + '、'.join(ys) + '）に入れる',
          "        raise NotImplementedError('model.py の区画 compute にモデルを書いてください')",
          '        # USER CODE END compute',
          f'        return torch.stack([{", ".join(ys)}], dim=1)', '']
    train = [quote + help_text + '\n自分で書く区画\n'
             '  definitions  import、課題、報酬、重みの探し方などの関数\n'
             '  train        train(run) の中身。学習した Model を返す\n'
             '  evaluate     evaluate(model, run) の中身。成績の dict を返す（記録しないなら None）\n\n'
             + '\n'.join(notes) + '\n' + quote,
             'import numpy as np', 'import torch', '',
             'from model import Model', '',
             '# USER CODE BEGIN definitions', (template/'train.py').read_text().rstrip('\n'),
             '# USER CODE END definitions', '', '',
             'def train(run):',
             '    ' + quote + f'学習して、学習済みの Model を返します。{cli} train が呼びます。' + quote,
             '    # USER CODE BEGIN train', body, '    # USER CODE END train', '', '',
             'def evaluate(model, run):',
             '    ' + quote + '学習後の成績を dict で返します。manifest.json の evaluation に記録されます。' + quote,
             '    # USER CODE BEGIN evaluate',
             '    return None  # 記録しないときは None のまま',
             '    # USER CODE END evaluate', '']
    return {'model.py': '\n'.join(py), 'train.py': '\n'.join(train)}


def goal_agent(folder):
    """A project of the goal-following example (s1 project new NAME --training --algorithm ppo|sac|bc).

    Its task.py and reward.py are copied before the first generate_training, project.json is written after."""
    import json
    spec = folder/'project.json'
    try:
        if spec.is_file() and json.loads(spec.read_text()).get('example') == 'ppo':
            return True
    except (ValueError, AttributeError):
        pass
    return (folder/'task.py').is_file() and (folder/'reward.py').is_file()


def generate_training(folder):
    """Create or refresh model.py and train.py from io.yaml, keeping user regions."""
    selected, model = require_model(folder/'io.yaml')
    check_training(selected, model)
    if goal_agent(folder):
        return write_generated(folder, model_starters(model, help_text=GOAL_AGENT_HELP, model_note=GOAL_AGENT_MODEL), False)
    return write_generated(folder, model_starters(model), False)


def check_model(model_class, model, cli, name):
    """Before training: the user's Model must have weights and its forward() must run on one row of zeros.
    Returns an error message for the user, or None. An untouched skeleton gets the message of its own TODO."""
    import torch
    try:
        net = model_class()
    except NotImplementedError as error:
        return str(error)
    if not any(p.requires_grad for p in net.parameters()):
        return (f'model.py の区画 layers に、学習する層がまだありません（例  self.hidden = torch.nn.Linear('
                f'{len(model["inputs"])}, 8)）。区画 layers と compute にモデルを書いてから {cli} train {name} を実行してください')
    try:
        with torch.no_grad():
            y = net(torch.zeros(1, training_input_width(model)))
    except NotImplementedError as error:
        return f'{error}。書いてから {cli} train {name} を実行してください'
    if not isinstance(y, torch.Tensor) or tuple(y.shape) != (1, len(model['outputs'])):
        return (f'model.py の forward() は形 (N, {len(model["outputs"])}) のテンソルを返してください'
                f'（入力 1 行で {tuple(getattr(y, "shape", ()))} でした）')
    return None


GOAL_INPUTS = ['pose.pose.pose.position.x', 'pose.pose.pose.position.y', 'pose.pose.pose.orientation.yaw',
          'target.x', 'target.y']
GOAL_OUTPUTS = ['velocity.linear.x', 'velocity.linear.y']


def check_goal_interface(model):
    io = describe(model)
    if io['inputs'] != GOAL_INPUTS or io['outputs'] != GOAL_OUTPUTS:
        raise ValueError('goal の入出力は次の順に指定してください。inputs=' + str(GOAL_INPUTS) +
                         ' outputs=' + str(GOAL_OUTPUTS))


def check_training(selected, model):
    outputs = {f.signal for f in model['outputs']}
    # 画像からの検出は train(run) で直接教師を作り、物理環境の act() は呼びません。
    if outputs == {'ball'} and training_input_width(model) == 360 * 1280:
        return
    usable = DRIVES + TRAIN_OUTPUTS
    if not outputs <= set(usable):
        raise ValueError('学習用 SIM が扱える出力は ' + '、'.join(usable) + ' です: '
                         + '、'.join(sorted(outputs - set(usable))))
    if len(outputs & set(DRIVES)) > 1:
        raise ValueError('車体を動かす出力（' + '、'.join(DRIVES) + '）は 1 つの信号にまとめてください')
