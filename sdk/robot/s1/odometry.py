"""Read-only planar body velocity estimation for S1 mecanum wheels."""
import math
from collections.abc import Mapping, Set
from numbers import Real


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("expected a real number")
    try:
        value = float(value)
    except OverflowError as exc:
        raise ValueError("number outside floating-point range") from exc
    if not math.isfinite(value):
        raise ValueError("expected a finite number")
    return value


def chassis_velocity(rad_s, radius=0.05, k=0.2):
    """Return body-frame vx, vy (m/s) and wz (rad/s), matching Mecanum::forward.

    Supply measured FL, FR, RL, RR angular speeds in rad/s, signed positive
    for forward travel at each wheel. Convert and reorder raw ESC data first.
    Geometry uses metres: radius is the wheel radius, k is half the wheelbase
    plus half the track width. Measurements are never clipped to command limits.
    """
    radius, k = _finite(radius), _finite(k)
    if radius <= 0 or k <= 0:
        raise ValueError("wheel radius and k must be positive")
    if isinstance(rad_s, (str, bytes, bytearray, Mapping, Set)):
        raise ValueError("expected ordered wheel rates in FL, FR, RL, RR order")
    try:
        fl, fr, rl, rr = rad_s
    except (TypeError, ValueError) as exc:
        raise ValueError("expected exactly four wheel rates") from exc
    fl, fr, rl, rr = map(_finite, (fl, fr, rl, rr))
    scale = radius / 4
    return dict(vx=_finite(scale * (fl + fr + rl + rr)),
                vy=_finite(scale * (-fl + fr + rl - rr)),
                wz=_finite(scale * (-fl + fr - rl + rr) / k))
