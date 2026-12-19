"""Selectable SIM worlds. No ROS: Physics builds the MuJoCo model from them.

arena (default): models/s1.xml as it is.
ball: the same arena with the target of sdk/training/ball-follow (visual.py): a sphere of radius
      0.05 m in one of the six training colours, on the floor in front of the robot. The walls
      are neutral grey and the coloured panels are gone, and the light is nearly flat, so that the
      camera image stays within what that training rendered (flat-shaded ball, grey backdrops).

The ball is a MuJoCo mocap body without contacts. Its position is a function of the simulation
time only, set on every physics step, so lockstep and live runs see the same path.

Environment (read when the SIM starts):
    S1_SIM_WORLD       arena | ball (launch argument world:=..., ROS parameter world)
    S1_SIM_BALL        static | circle | line                         (default static)
    S1_SIM_BALL_AT     X,Y in the odom frame, metres: the ball, or the centre of its path (0.8,0)
    S1_SIM_BALL_SPAN   circle radius, or half the length of the line, metres            (0.3)
    S1_SIM_BALL_SPEED  speed along the path, m/s                                       (0.15)
    S1_SIM_BALL_COLOR  red | green | blue | yellow | magenta | cyan | R,G,B             (red)
"""
import math
import os
from pathlib import Path
from xml.etree import ElementTree

WORLDS = ('arena', 'ball')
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
    def __init__(self, path='static', at=(.8, 0.), span=.3, speed=.15, color=PALETTE['red']):
        if path not in PATHS:
            raise ValueError(f'S1_SIM_BALL={path!r}: expected one of {", ".join(PATHS)}')
        self.path, self.at, self.span, self.speed = path, tuple(map(float, at)), float(span), float(speed)
        self.color = tuple(int(c) for c in color)
        if len(self.at) != 2 or len(self.color) != 3 or not all(0 <= c <= 255 for c in self.color):
            raise ValueError('invalid ball position or colour')
        reach = 0. if path == 'static' else self.span
        if max(map(abs, self.at)) + reach > _ARENA:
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
        return x, y, BALL_RADIUS

    def describe(self):
        text = f'{self.path} at {self.at[0]:.2f},{self.at[1]:.2f} m'
        if self.path != 'static':
            text += f', span {self.span:.2f} m, {self.speed:.2f} m/s'
        return text + ', colour %d,%d,%d' % self.color


def model_xml(path, world='arena', ball=None):
    """The MuJoCo XML of a world. arena returns models/s1.xml unchanged."""
    text = Path(path).read_text(encoding='utf-8')
    if world_name(world) == 'arena':
        return text
    ball = ball or Ball.from_env()
    root = ElementTree.fromstring(text)
    # Nearly flat light: the training ball has one colour (no shading, no highlight).
    # Ball centre facing the camera: ambient + headlight diffuse = 1, so its pixels have the colour.
    visual = root.find('visual')
    head = visual.find('headlight')
    head.set('ambient', '.8 .8 .8')
    head.set('diffuse', '.2 .2 .2')
    head.set('specular', '0 0 0')
    worldbody = root.find('worldbody')
    for light in worldbody.findall('light'):
        worldbody.remove(light)
    for geom in list(worldbody.findall('geom')):
        name = geom.get('name')
        if name in BALL_WALLS:
            geom.set('rgba', '%.2f %.2f %.2f 1' % BALL_WALLS[name])
        elif geom.get('type') == 'plane':
            geom.set('rgba', '1 1 1 1')  # the grey checker texture itself, without the default tint
        else:
            worldbody.remove(geom)  # the coloured panels: ball-coloured clutter
    asset = root.find('asset')
    ElementTree.SubElement(asset, 'material', name='ball', specular='0', shininess='0', reflectance='0')
    x, y, z = ball.position(0.)
    body = ElementTree.SubElement(worldbody, 'body', name='ball', mocap='true', pos=f'{x} {y} {z}')
    ElementTree.SubElement(body, 'geom', name='ball', type='sphere', size=str(BALL_RADIUS),
                           material='ball', contype='0', conaffinity='0', mass='.05',
                           rgba='%.6f %.6f %.6f 1' % tuple(c/255 for c in ball.color))
    return ElementTree.tostring(root, encoding='unicode')
