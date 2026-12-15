"""Offline analysis of a caller-labelled, positive, single-wheel ESC trial.

No wheel position or physical direction is inferred independently. The returned
sign converts the observed raw direction to the direction labelled positive by
the operator. All slots are zero-based, before any wheel reordering.
"""
from collections.abc import Mapping
from statistics import median


def _values(sample, key, lo, hi):
    values = sample.get(key)
    if not isinstance(values, (list, tuple)) or len(values) != 4 or any(
            type(v) is not int or not lo <= v <= hi for v in values):
        raise ValueError("invalid " + key)
    return values


def _period(steps, wraps, largest):
    # Estimate the missing travel across a discontinuity from its immediate
    # neighbours. One discontinuity alone could just be a sensor reset.
    if len(wraps) < 2:
        return None
    estimates = []
    for i in wraps:
        if not 0 < i < len(steps) - 1:
            continue
        left, middle, right = steps[i-1:i+2]
        if min(left, right) <= 0 or abs(left - right) > max(2, .1 * max(left, right)):
            continue
        estimates.append((left + right) / 2 - middle)
    if len(estimates) < 2 or max(estimates) - min(estimates) > 2:
        return None
    value = round(median(estimates))
    if not largest < value <= 32768 or any(abs(x) * 2 >= value for x in steps if x > 0):
        return None
    return value


def analyze_wheel(samples):
    """Return calibration evidence or raise ValueError for an unusable trial.

    Require at least seven distinct clocks on every slot, six moving updates,
    dominant travel and matching speed/angle signs. Exact repeats do not count.
    time_raw is uint32; a regular rollover is allowed. counts_per_rev assumes
    one angle cycle per revolution and remains None without repeatable wraps.
    """
    tracks = [[] for _ in range(4)]
    for sample in samples:
        if not isinstance(sample, Mapping):
            raise ValueError("expected ESC dictionary")
        clocks = _values(sample, "time_raw", 0, 0xffffffff)
        angles = _values(sample, "angle_raw", 0, 32767)
        speeds = _values(sample, "speed_raw", -32768, 32767)
        if not any(clocks) and not any(angles) and not any(speeds):
            if tracks[0]:
                raise ValueError("ESC reset")
            continue
        for track, row in zip(tracks, zip(clocks, angles, speeds)):
            if track:
                elapsed = (row[0] - track[-1][0]) % (1 << 32)
                if elapsed >= 1 << 31:
                    raise ValueError("backward ESC clock")
                if elapsed == 0:
                    if row != track[-1]:
                        raise ValueError("conflicting repeated ESC clock")
                    continue
            track.append(row)

    for track in tracks:
        if len(track) < 7:
            raise ValueError("insufficient fresh samples")
        intervals = [(b[0] - a[0]) % (1 << 32) for a, b in zip(track, track[1:])]
        if max(intervals) > 5 * median(intervals):
            raise ValueError("ESC clock gap")

    activity = [sum(abs(v) for _, _, v in track) / len(track) for track in tracks]
    slot = max(range(4), key=activity.__getitem__)
    if not activity[slot] or any(v * 5 >= activity[slot] for i, v in enumerate(activity) if i != slot):
        raise ValueError("no dominant wheel")
    track = tracks[slot]
    speeds = [v for _, _, v in track if v]
    if len(speeds) < 6 or abs(sum(speeds)) < .9 * sum(map(abs, speeds)):
        raise ValueError("insufficient or reversing speed")
    sign = 1 if sum(speeds) > 0 else -1
    steps = [sign * (b[1] - a[1]) for a, b in zip(track, track[1:])]
    forward = [step for step in steps if step > 0]
    if len(forward) < 6 or sum(forward) < 16:
        raise ValueError("insufficient angle change")
    typical = median(forward)
    largest = max(row[1] for row in track)
    wraps = []
    for i, step in enumerate(steps):
        if step < -max(4 * typical, largest / 2):
            wraps.append(i)
        elif step < -1 or step > 5 * typical or step >= 16384:
            raise ValueError("inconsistent angle direction or step")
    for i, other in enumerate(tracks):
        if i == slot:
            continue
        values = [row[1] for row in other]
        if max(values) - min(values) > max(2, 0.1 * min(sum(forward), largest)):
            raise ValueError("multiple moving angles")
    return dict(slot=slot, sign=sign, counts_per_rev=_period(steps, wraps, largest),
                wraps=len(wraps), fresh_samples=len(track), estimated=True,
                physical_verified=False)
