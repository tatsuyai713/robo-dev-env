"""Read-only ESC angle unwrapping. Estimates are relative to a continuous segment."""
from math import tau
from .odometry import chassis_velocity


class EncoderTracker:
    # The user's robomaster_ros chassis.py lists FR, FL, RL, RR and +,-,-,+.
    order = (1, 0, 2, 3)
    signs = (-1, 1, -1, 1)

    def __init__(self, *, modulus=32768, max_gap_ns=100_000_000):
        if type(modulus) is not int or not 2 <= modulus <= 32768:
            raise ValueError("invalid ESC modulus")
        if type(max_gap_ns) is not int or max_gap_ns <= 0:
            raise ValueError("invalid gap")
        self.modulus = modulus
        self.max_gap_ns = max_gap_ns
        self.last = None
        self.segments = [0]*4
        self.counts = [0]*4

    def update(self, esc, wire_seq, mono_ns):
        def ordered(key):
            return [esc[key][i] for i in self.order]
        angles = ordered('angle_raw')
        speeds = ordered('speed_raw')
        clocks = ordered('time_raw')
        status = ordered('status_raw')
        # The first stock message can contain an uninitialized all-zero ESC block.
        # Do not integrate from that artificial origin. One counter may wrap alone.
        blank = not any(angles + speeds + clocks + status)
        gap = None
        if self.last is None:
            gap = 'start'
        else:
            seq, stamp, prev, times = self.last
            if (wire_seq-seq) % 65536 != 1:
                gap = 'sequence_gap'
            elif not 0 < mono_ns-stamp <= self.max_gap_ns:
                gap = 'time_gap'
        relative, rates, reasons, fresh = [], [], [], []
        for i, sign in enumerate(self.signs):
            reason = gap
            delta = None
            if blank:
                reason = 'uninitialized'
                angles[i] = None
            elif angles[i] is None or not 0 <= angles[i] < self.modulus:
                angles[i] = None
                reason = 'invalid_angle'
            elif not gap:
                elapsed = (clocks[i]-times[i]) % (1 << 32)
                if prev[i] is None:
                    reason = 'restart'
                elif elapsed >= 1 << 31:
                    reason = 'clock_reset'
                elif not elapsed:
                    reason = 'repeated' if angles[i] == prev[i] else 'clock_conflict'
                else:
                    step = (angles[i]-prev[i]) % self.modulus
                    if step*2 == self.modulus:
                        reason = 'ambiguous_half_turn'
                    else:
                        delta = sign * (step-self.modulus if step*2>self.modulus else step)
            if delta is not None:
                self.counts[i] += delta
            elif reason != 'repeated':
                self.segments[i] += 1
                self.counts[i] = 0
            fresh.append(delta is not None)
            relative.append(self.counts[i] if angles[i] is not None else None)
            rates.append(sign*speeds[i]*tau/60)
            reasons.append(reason)
        self.last = None if blank else (wire_seq, mono_ns, angles, clocks)
        return dict(order=['FL','FR','RL','RR'], estimated=True, modulus=self.modulus,
                    angle_raw=angles, speed_raw=speeds, polarity=list(self.signs),
                    relative_counts=relative, segment=self.segments.copy(),
                    fresh=fresh, reason=reasons, time_raw=clocks, status_raw=status,
                    rad_s=rates, chassis=chassis_velocity(rates) if all(fresh) else None)
