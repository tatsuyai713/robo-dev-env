"""World selection shared by the S1 APP launcher and keyboard teleoperation."""
from pathlib import Path
import sys
import os
import re

BALL_WORLDS = ('ball', 'ball-panels', 'ball-dark', 'ball-court')


def add_arguments(parser):
    parser.add_argument('--world-file', type=Path, help='背景と物体一覧を定義した 3D シーンの JSON')
    parser.add_argument('--world', choices=('arena', *BALL_WORLDS),
                        help='起動する SIM の世界。arena（既定、色パネル）、ball（灰色の壁と球）、'
                             'ball-panels（色パネルと球）、ball-dark（暗灰色の背景と球）、'
                             'ball-court（緑の床、白いコート線と球）')
    parser.add_argument('--ball', choices=('static', 'circle', 'line'),
                        help='ボールの動き。static（既定、静止）、circle（円）、line（左右に往復）')
    parser.add_argument('--ball-at', metavar='X,Y',
                        help='ボールの位置 m。出発時の車体から見て X が前、Y が左（既定 0.8,0）')
    parser.add_argument('--ball-color', metavar='色',
                        help='ボールの色。red、green、blue、yellow、magenta、cyan か R,G,B（0〜255）')


def validate(parser, args):
    if args.world_file is not None:
        if any(v is not None for v in (args.world, args.ball, args.ball_at, args.ball_color)):
            parser.error('--world-file と --world や --ball 系の指定は併用できません')
        # ROS や物理エンジンを起動する前に、SIM と共通の検査を通す。
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'robot/s1/ros2/s1_ros2'))
        try:
            from s1_ros2 import scene
            args.world, args.objects = scene.parse_world(args.world_file.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            parser.error(f'--world-file {args.world_file}: {error}')
        finally:
            sys.path.pop(0)
        return
    if any(v is not None for v in (args.ball, args.ball_at, args.ball_color)) and args.world not in BALL_WORLDS:
        parser.error('--ball、--ball-at、--ball-color には --world で ' + '、'.join(BALL_WORLDS) + ' のいずれかを指定します')
    if args.ball_at is not None and not re.fullmatch(r'-?\d+(\.\d+)?,-?\d+(\.\d+)?', args.ball_at):
        parser.error('--ball-at は 0.8,0.2 のように X,Y（m）で指定してください')


def apply(args):
    """Pass only explicit overrides to the scene created by this command."""
    if args.world_file is not None:
        os.environ['S1_SIM_OBJECTS'] = args.objects
    elif args.world:
        os.environ.pop('S1_SIM_OBJECTS', None)
    for name in ('world', 'ball', 'ball_at', 'ball_color'):
        value = getattr(args, name)
        if value:
            os.environ['S1_SIM_' + name.upper()] = value
