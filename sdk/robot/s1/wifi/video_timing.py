"""PC-side diagnostics for complete 15 Hz S1 camera and test-pattern frames."""
from collections import deque
import json
import math
import sys
import time


class VideoTiming:
    """Wrap the gateway publisher. One instance per stream, one writer.

    Frame intervals begin after Wi-Fi packet validation. Timed VIDEO polls
    measure command send to first decrypted chunk and from that chunk to
    complete validated frame. WAIT and END responses are not frames.
    A gap of two nominal periods
    can reflect buffering or scheduling, so it is never counted as packet loss.
    Only the latest 150 samples are retained for percentiles.
    """
    def __init__(self, publish, source):
        self.publish = publish
        self.source = source
        self.first = self.previous = None
        self.frames = self.gaps = self.failures = self.bytes = 0
        self.intervals = deque(maxlen=150)
        self.publish_times = deque(maxlen=150)
        self.last_report = None
        self.first_chunk_times = deque(maxlen=150)
        self.frame_ready_times = deque(maxlen=150)
        self.poll_ns = self.chunk_ns = None

    def poll_started(self):
        # Start after acquiring the TLS lock; exclude scheduling and other commands.
        self.poll_ns = time.monotonic_ns()
        self.chunk_ns = None

    def first_chunk(self):
        self.chunk_ns = time.monotonic_ns()

    def frame_ready(self):
        if self.poll_ns is not None and self.chunk_ns is not None:
            self.first_chunk_times.append(self.chunk_ns - self.poll_ns)
            self.frame_ready_times.append(time.monotonic_ns() - self.chunk_ns)
            self.poll_ns = self.chunk_ns = None

    def __call__(self, frame, metadata=None):
        now = time.monotonic_ns()
        if self.first is None:
            self.first = self.last_report = now
        else:
            interval = now - self.previous
            self.intervals.append(interval)
            if interval * 15 >= 2_000_000_000:
                self.gaps += 1
        self.previous = now
        self.frames += 1
        self.bytes += len(frame)
        try:
            self.publish(frame, metadata)
        except Exception:
            self.failures += 1
            raise
        self.publish_times.append(time.monotonic_ns() - now)
        if now - self.last_report >= 10_000_000_000:
            self.report()
            self.last_report = now

    def snapshot(self):
        def p95_ms(values):
            if values:
                return round(sorted(values)[math.ceil(.95 * len(values)) - 1] / 1e6, 3)
        fps = None
        if self.frames > 1 and self.previous > self.first:
            fps = round((self.frames - 1) * 1e9 / (self.previous - self.first), 3)
        return dict(source=self.source, received_frames=self.frames, received_bytes=self.bytes,
                    receive_fps=fps, gaps_ge_2_periods=self.gaps, publish_failures=self.failures,
                    interval_p95_ms=p95_ms(self.intervals), publish_p95_ms=p95_ms(self.publish_times),
                    poll_to_first_chunk_p95_ms=p95_ms(self.first_chunk_times),
                    first_chunk_to_frame_p95_ms=p95_ms(self.frame_ready_times))

    def report(self):
        try:
            print('S1_VIDEO', json.dumps(self.snapshot(), separators=(',', ':')), file=sys.stderr)
        except OSError:
            pass  # A closed diagnostics pipe must not interrupt the video stream.
