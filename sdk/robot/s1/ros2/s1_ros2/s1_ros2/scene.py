"""Selectable SIM worlds. No ROS: Physics builds the MuJoCo model from them.

arena (default): models/s1.xml as it is.
ball: the same arena with the target of sdk/training/ball-follow (visual.py): a sphere of radius
      0.05 m in one of the six training colours, on the floor in front of the robot. The walls
      are neutral grey and the coloured panels are gone, and the light is nearly flat, so that the
      camera image stays within what that training rendered (flat-shaded ball, grey backdrops).

ball-panels: arena の色付きの壁とパネルを残す。
ball-dark: 暗灰色の無地の床と壁。
ball-court: 緑の床に白いコート線、薄灰色の壁。

The ball is a MuJoCo mocap body without contacts. Its position is a function of the simulation
time only, set on every physics step, so lockstep and live runs see the same path.

Environment (read when the SIM starts):
    S1_SIM_WORLD       arena | ball | ball-panels | ball-dark | ball-court (launch argument world:=..., ROS parameter world)
    S1_SIM_OBJECTS     球と箱の JSON 配列。指定時は下記の単一球の設定を置き換える。
    S1_SIM_BALL        static | circle | line                         (default static)
    S1_SIM_BALL_AT     X,Y in the odom frame, metres: the ball, or the centre of its path (0.8,0)
    S1_SIM_BALL_SPAN   circle radius, or half the length of the line, metres            (0.3)
    S1_SIM_BALL_SPEED  speed along the path, m/s                                       (0.15)
    S1_SIM_BALL_COLOR  red | green | blue | yellow | magenta | cyan | R,G,B             (red)
"""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
from xml.etree import ElementTree

WORLDS = ('arena', 'ball', 'ball-panels', 'ball-dark', 'ball-court')
BALL_RADIUS = .05  # visual.py camera(): x*x+y*y+z*z-.05**2
# visual.py Scene.reset palette (the training scales each one by 0.75 to 1.0).
PALETTE = dict(red=(225, 35, 35), green=(25, 215, 40), blue=(30, 55, 225),
               yellow=(230, 210, 25), magenta=(220, 35, 180), cyan=(25, 195, 215))
PATHS = ('static', 'circle', 'line')
# Neutral grey walls, as the plain walls of backgrounds.scenery (grey 0.1 to 0.9, little chroma).
BALL_WALLS = dict(east=(.52, .52, .52), west=(.44, .44, .44), north=(.48, .48, .48), south=(.40, .40, .40))
_ARENA = 1.9  # the ball stays this far from the centre, inside the walls at 2 m


def world_name(value=None):
    value = (value if value is not None else os.getenv('S1_SIM_WORLD', '')).strip() or 'arena'
    if value not in WORLDS:
        raise ValueError(f'S1_SIM_WORLD={value!r}: expected one of {", ".join(WORLDS)}')
    return value


def _number(text, name, low, high):
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not low <= value <= high:
        raise ValueError(f'{name}={text!r}: expected a number in [{low:g}, {high:g}]')
    return value


class Ball:
    """The ball's path and colour. position(t): (x, y, z) in metres in the odom frame at t s."""
    def __init__(self, path='static', at=(.8, 0.), span=.3, speed=.15, color=PALETTE['red'],
                 *, z=None, radius=BALL_RADIUS, name='ball', target=None):
        if path not in PATHS:
            raise ValueError(f'S1_SIM_BALL={path!r}: expected one of {", ".join(PATHS)}')
        self.path, self.at, self.span, self.speed = path, tuple(map(float, at)), float(span), float(speed)
        self.color = tuple(int(c) for c in color)
        if len(self.at) != 2 or len(self.color) != 3 or not all(0 <= c <= 255 for c in self.color):
            raise ValueError('invalid ball position or colour')
        reach = 0. if path == 'static' else self.span
        self.z, self.radius = radius if z is None else z, radius
        self.id, self.target = name, target
        # 従来の指定には従来の範囲を適用する。JSON は物体ごとの半径と軌道で検証済み。
        if z is None and max(map(abs, self.at)) + reach > _ARENA:
            raise ValueError(f'the ball path must stay within {_ARENA} m of the arena centre')

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        path = env.get('S1_SIM_BALL', '').strip() or 'static'
        text = env.get('S1_SIM_BALL_AT', '').strip() or '0.8,0'
        parts = text.split(',')
        if len(parts) != 2:
            raise ValueError(f'S1_SIM_BALL_AT={text!r}: expected X,Y in metres')
        at = tuple(_number(p, 'S1_SIM_BALL_AT', -_ARENA, _ARENA) for p in parts)
        span = _number(env.get('S1_SIM_BALL_SPAN', '').strip() or '0.3', 'S1_SIM_BALL_SPAN', .01, 1.5)
        speed = _number(env.get('S1_SIM_BALL_SPEED', '').strip() or '0.15', 'S1_SIM_BALL_SPEED', 0., 1.5)
        name = env.get('S1_SIM_BALL_COLOR', '').strip() or 'red'
        if name in PALETTE:
            color = PALETTE[name]
        else:
            values = name.split(',')
            if len(values) != 3:
                raise ValueError(f'S1_SIM_BALL_COLOR={name!r}: expected {", ".join(PALETTE)} or R,G,B')
            color = tuple(round(_number(v, 'S1_SIM_BALL_COLOR', 0, 255)) for v in values)
        return cls(path, at, span, speed, color)

    def position(self, t):
        x, y = self.at
        if self.path == 'circle':
            # Counter-clockwise around AT, from the point nearest to the robot's start (-x side).
            angle = math.pi + self.speed*t/self.span
            x, y = x+self.span*math.cos(angle), y+self.span*math.sin(angle)
        elif self.path == 'line':
            # Across the view (along y): from AT to the left end, back through AT to the right end, ...
            phase = (self.speed*t/self.span) % 4.
            y += self.span*(phase if phase < 1 else 2-phase if phase < 3 else phase-4)
        return x, y, self.z

    def describe(self):
        text = f'{self.path} at {self.at[0]:.2f},{self.at[1]:.2f} m'
        if self.path != 'static':
            text += f', span {self.span:.2f} m, {self.speed:.2f} m/s'
        return text + ', colour %d,%d,%d' % self.color


@dataclass
class Box:
    """中心と各軸の全幅をメートルで指定する、描画専用の直方体。"""
    center: tuple
    size: tuple
    color: tuple
    id: str

    def position(self, t):
        return self.center


def _scalar(value, field, low, high):
    # bool は Python では int の派生型だが、JSON の数値としては受け付けない。
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f'{field} は {low}〜{high} の数値で指定してください')
    return float(value)


def _vector(item, key, low, high):
    values = item.get(key)
    if not isinstance(values, list) or len(values) != 3:
        raise ValueError(f'{key} は 3 要素の配列で指定してください')
    return tuple(_scalar(v, key, low, high) for v in values)


def _parse_object(item, index):
    if not isinstance(item, dict) or item.get('type') not in ('sphere', 'box'):
        raise ValueError('type は sphere または box を指定してください')
    sphere = item['type'] == 'sphere'
    allowed = {'type', 'id', 'position', 'color'}
    allowed.update(('radius', 'motion', 'span', 'speed', 'target') if sphere else ('size',))
    extra = set(item) - allowed
    if extra:
        raise ValueError(f'未対応の項目 {", ".join(sorted(extra))}')
    name = item.get('id', f'object_{index}')
    if not isinstance(name, str) or not name.strip():
        raise ValueError('id は空でない文字列で指定してください')
    position = _vector(item, 'position', -2, 2)
    _vector(item, 'color', 0, 255)
    color = tuple(item['color'])
    if any(type(c) is not int for c in color):
        raise ValueError('color は RGB の整数で指定してください')
    if sphere:
        radius = _scalar(item.get('radius'), 'radius', 0, 2)
        motion = item.get('motion', 'static')
        if motion not in PATHS:
            raise ValueError('motion は static、circle、line のいずれかです')
        span = _scalar(item.get('span', .3), 'span', .01, 1.5)
        speed = _scalar(item.get('speed', .15), 'speed', 0, 1.5)
        if 'target' in item and type(item['target']) is not bool:
            raise ValueError('target は true または false で指定してください')
        # line は y 方向だけ、circle は x・y の両方に動く。軌道の端でも壁の内側に収める。
        dx = radius + (span if motion == 'circle' else 0)
        dy = radius + (span if motion != 'static' else 0)
        dz = radius
    else:
        size = _vector(item, 'size', 0, 4)
        dx, dy, dz = (length / 2 for length in size)
    x, y, z = position
    if min(dx, dy, dz) <= 0 or abs(x)+dx > 2 or abs(y)+dy > 2 or z < dz:
        raise ValueError('寸法は正の値とし、移動範囲も含めて床より上、四方の壁の内側に配置してください')
    if sphere:
        return Ball(motion, (x, y), span, speed, color, z=z, radius=radius,
                    name=name, target=item.get('target'))
    return Box(position, size, color, name)


def parse_objects(text):
    """CLI と両 SIM で同じ JSON を検証する。空配列は背景のみを意味する。"""
    try:
        items = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f'S1_SIM_OBJECTS の JSON を読めません: {exc}') from None
    if not isinstance(items, list):
        raise ValueError('S1_SIM_OBJECTS は JSON 配列で指定してください')
    result = []
    names = set()
    has_target = False
    for i, item in enumerate(items):
        try:
            obj = _parse_object(item, i)
            if obj.id in names:
                raise ValueError(f'id が重複しています: {obj.id}')
            names.add(obj.id)
            if isinstance(obj, Ball) and obj.target:
                if has_target:
                    raise ValueError('target=true を指定できる球は 1 個です')
                has_target = True
            result.append(obj)
        except ValueError as exc:
            raise ValueError(f'S1_SIM_OBJECTS[{i}]: {exc}') from None
    return result


def parse_world(text):
    """--world-file を読み、背景名と S1_SIM_OBJECTS に渡す検証済み JSON 文字列を返す。"""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f'world-file の JSON を読めません: {exc}') from None
    if not isinstance(data, dict) or 'objects' not in data or set(data) - {'background', 'objects'}:
        raise ValueError('objects 配列と任意の background を指定してください')
    background = data.get('background', 'ball')
    if background not in WORLDS:
        raise ValueError('background は ' + ', '.join(WORLDS))
    objects = json.dumps(data['objects'], allow_nan=False, separators=(',', ':'))
    parse_objects(objects)
    return background, objects


def objects_for(world, ball=None):
    """明示した配列が従来の球を置き換える。未指定なら従来の環境変数をそのまま使う。"""
    world = world_name(world)
    if 'S1_SIM_OBJECTS' in os.environ:
        return parse_objects(os.environ['S1_SIM_OBJECTS'])
    return [] if world == 'arena' else [ball or Ball.from_env()]


def primary_ball(objects):
    """sim/ball に送る球。明示した対象を優先し、なければ target を省略した最初の球。"""
    balls = [obj for obj in objects if isinstance(obj, Ball) and obj.target is not False]
    return next((obj for obj in balls if obj.target), balls[0] if balls else None)


def render_objects(objects, t):
    """各物体の現在位置を計算し、Isaac のカメラにそのまま送れる JSON 用の値にする。"""
    result = []
    for obj in objects:
        shape = dict(type='sphere', radius=obj.radius) if isinstance(obj, Ball) else dict(type='box', size=list(obj.size))
        result.append(dict(id=obj.id, position=list(obj.position(t)), color=list(obj.color), **shape))
    return result


# models/s1.xml の市松模様。昇順の床座標で i+j が偶数のタイルは明色になる。
_GRID_LIGHT = (.55, .60, .64)
_GRID_DARK = (.24, .29, .34)
_GRID_TINT = (.23, .28, .33)


def background(world):
    """両 SIM で共有する床と箱の配置。位置は中心、寸法は全幅（m）、色は RGB 各 0〜255。"""
    world = world_name(world)
    panels = world in ('arena', 'ball-panels')
    tint = _GRID_TINT if panels else (1., 1., 1.)
    floor = dict(size=4., tile=.5,
                 color=[round(255*c*t) for c, t in zip(_GRID_LIGHT, tint)],
                 alternate=[round(255*c*t) for c, t in zip(_GRID_DARK, tint)])
    boxes = []

    def box(name, position, size, color):
        boxes.append(dict(id=name, position=list(position), size=list(size), color=list(color)))

    # 最初の 4 個は衝突判定のある壁。パネルと白線は表示専用。
    if panels:
        walls = [(56, 128, 217), (250, 138, 59), (51, 166, 110), (166, 77, 196)]
    elif world == 'ball':
        walls = [tuple(round(255*c) for c in rgb) for rgb in BALL_WALLS.values()]
    else:
        court = world == 'ball-court'
        floor.update(color=[43, 123, 77] if court else [36]*3, alternate=None)
        gray = 204 if court else 56
        walls = [(gray,)*3]*4
    box('east', (2.01, 0., .9), (.02, 4., 1.8), walls[0])
    box('west', (-2.01, 0., .9), (.02, 4., 1.8), walls[1])
    box('north', (0., 2.01, .9), (4., .02, 1.8), walls[2])
    box('south', (0., -2.01, .9), (4., .02, 1.8), walls[3])
    if panels:
        box('yellow', (1.98, .58, .33), (.02, .34, .66), (255, 189, 36))
        box('red', (1.98, -.6, .19), (.02, .4, .38), (240, 71, 48))
        box('white', (1.98, 0., .24), (.02, .16, .16), (240, 245, 255))
    elif world == 'ball-court':
        # 白線の幅は 4 cm。床と描画が重ならないよう、上面を 0.2 mm 浮かせる。
        for i, x in enumerate((-1.5, 0., 1.5)):
            box(f'line_x{i}', (x, 0., .0001), (.04, 3.04, .0002), (255,)*3)
        for i, y in enumerate((-1.5, 1.5)):
            box(f'line_y{i}', (0., y, .0001), (3.04, .04, .0002), (255,)*3)
    return dict(floor=floor, boxes=boxes)


def _background(worldbody, asset, world):
    """共通の背景を MuJoCo の単位（半幅、RGB 各 0〜1）に直す。"""
    layout = background(world)
    floor = layout['floor']
    plane = worldbody.find("geom[@type='plane']")
    plain = floor['alternate'] is None
    if plain:
        # 水平な床には正面からの照明が当たらない。環境光 0.8 に発光 0.2 を足して指定色にする。
        ElementTree.SubElement(asset, 'material', name='plain_floor', emission='.2', specular='0')
        plane.set('material', 'plain_floor')
        plane.set('rgba', '%.6f %.6f %.6f 1' % tuple(c/255 for c in floor['color']))
    else:
        # MuJoCo は模様と床の色を別々に設定し、描画時に掛け合わせる。
        texture = asset.find("texture[@name='grid']")
        texture.set('rgb1', '%.2f %.2f %.2f' % _GRID_DARK)
        texture.set('rgb2', '%.2f %.2f %.2f' % _GRID_LIGHT)
        repeat = floor['size'] / (2 * floor['tile'])
        asset.find("material[@name='tile']").set('texrepeat', f'{repeat} {repeat}')
        plane.set('rgba', '1 1 1 1' if world == 'ball' else '%.2f %.2f %.2f 1' % _GRID_TINT)

    # 既存の壁の接触設定は維持し、装飾だけを置き換える。
    for geom in worldbody.findall('geom'):
        if geom is not plane and geom.get('name') not in BALL_WALLS:
            worldbody.remove(geom)
    for box in layout['boxes']:
        name = box['id']
        if name in BALL_WALLS:
            geom = worldbody.find(f"geom[@name='{name}']")
        else:
            geom = ElementTree.SubElement(worldbody, 'geom', type='box', contype='0', conaffinity='0')
            if plain:
                geom.set('material', 'plain_floor')
        geom.set('pos', ' '.join(map(str, box['position'])))
        geom.set('size', ' '.join(str(v/2) for v in box['size']))
        fmt = '%.6f %.6f %.6f 1' if plain else '%.2f %.2f %.2f 1'
        geom.set('rgba', fmt % tuple(c/255 for c in box['color']))


def model_xml(path, world='arena', ball=None, *, objects=None):
    """背景と表示物から MuJoCo モデルを作る。従来の arena は元の XML を返す。"""
    text = Path(path).read_text(encoding='utf-8')
    world = world_name(world)
    if objects is None:
        objects = objects_for(world, ball)
    if world == 'arena' and not objects:
        return text
    root = ElementTree.fromstring(text)
    worldbody = root.find('worldbody')
    asset = root.find('asset')
    if world != 'arena':
        # 学習時と同じく球の正面は指定色にする。arena の照明、壁、パネルは変更しない。
        head = root.find('visual/headlight')
        head.set('ambient', '.8 .8 .8')
        head.set('diffuse', '.2 .2 .2')
        head.set('specular', '0 0 0')
        for light in worldbody.findall('light'):
            worldbody.remove(light)
        _background(worldbody, asset, world)
    ElementTree.SubElement(asset, 'material', name='ball', specular='0', shininess='0', reflectance='0')
    primary = primary_ball(objects)
    for i, obj in enumerate(objects):
        # XML の名前はモデル内で一意にする。利用者の id が既存の車体や壁の名前と重なってもよい。
        name = 'ball' if obj is primary else f'visual_object_{i}'
        pos = ' '.join(map(str, obj.position(0.)))
        body = ElementTree.SubElement(worldbody, 'body', name=name, mocap='true', pos=pos)
        sphere = isinstance(obj, Ball)
        size = str(obj.radius) if sphere else ' '.join(str(v/2) for v in obj.size)
        ElementTree.SubElement(body, 'geom', name=name, type='sphere' if sphere else 'box', size=size,
                               material='ball', contype='0', conaffinity='0', mass='.05',
                               rgba='%.6f %.6f %.6f 1' % tuple(c/255 for c in obj.color))
    return ElementTree.tostring(root, encoding='unicode')
