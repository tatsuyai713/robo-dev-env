"""Shared Wi-Fi camera and encoded test-pattern options. No ROS or TLS imports."""

FULL = '1280x720'
SMALL = '640x360'


def add_video_options(parser):
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument('--camera', type=lambda v: v if v=='live' else int(v), metavar='FRAMES|live',
                         help='stream live or 1..300 camera frames with dji_camera already stopped')
    sources.add_argument('--onboard-pattern', type=int, metavar='FRAMES',
                         help='stream 1..300 synthetic frames from the onboard encoder')
    parser.add_argument('--camera-size', choices=(FULL, SMALL),
                        help='onboard H.264 size for camera or pattern (default 1280x720, GPU scaling at 640x360)')
    parser.add_argument('--vision', choices=('bright',),
                        help='include onboard bright-region measurements with each frame')
    return sources


def check_video_options(parser, args):
    count = args.camera if args.camera is not None else args.onboard_pattern
    if count is None:
        if args.vision is not None:
            parser.error('--vision requires --camera or --onboard-pattern')
        if args.camera_size is not None:
            parser.error('--camera-size requires --camera or --onboard-pattern')
    elif count == 'live':
        if args.vision:
            parser.error('live camera does not support --vision')
    elif not 1 <= count <= 300:
        parser.error('expected 1..300 camera or pattern frames')


def video_args(args):
    if args.camera is not None:
        flags = ['--camera', str(args.camera)]
    elif args.onboard_pattern is not None:
        flags = ['--onboard-pattern', str(args.onboard_pattern)]
    else:
        return []
    if args.camera_size is not None:
        flags.extend(['--camera-size', args.camera_size])
    if args.vision is not None:
        flags.extend(['--vision', args.vision])
    return flags


def start_command(source, count, size, vision=None):
    if type(count) is not int or not 1 <= count <= 300:
        raise ValueError('expected 1..300 video frames')
    if size not in (FULL, SMALL):
        raise ValueError('expected 1280x720 or 640x360')
    if vision not in (None, 'bright'):
        raise ValueError('expected bright vision or no vision')
    if size == SMALL:
        source += '_SMALL'
    if vision:
        source += '_VISION'
    return f'{source} {count}'
