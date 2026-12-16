"""Shared Wi-Fi camera and encoded test-pattern options. No ROS or TLS imports."""

FULL = '1280x720'
SMALL = '640x360'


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


def calibration_command(profile, serial, size):
    """Serialize the original double coefficients, never the pixel maps."""
    import math
    try:
        w, h = map(int, size.split('x'))
        k, d = profile['k'], profile['d']
        if (profile['serial'] != serial or profile['distortion_model'] != 'plumb_bob'
                or (profile['width'], profile['height']) != (w, h)
                or len(k) != 9 or len(d) != 5):
            raise ValueError
        params = [k[0], k[4], k[2], k[5], *d]
        if (not all(math.isfinite(x) for x in params) or not 1 < k[0] < 1e5
                or not 1 < k[4] < 1e5 or not 0 < k[2] < w or not 0 < k[5] < h
                or any(abs(x)>100 for x in d)):
            raise ValueError
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        raise ValueError('Invalid S1 camera calibration for this serial or resolution') from exc
    return f'CALIB {w} ' + ' '.join(format(x, '.17g') for x in params)
