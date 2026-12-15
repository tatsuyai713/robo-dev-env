"""Record interleaved S16_LE Zenoh samples to a new PCM WAV file."""
import math
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import wave


def record(session, topic, path, duration, rate=48000, channels=2):
    """Record for at most duration seconds, returning JSON-safe capture stats.

    Each sample is a raw chunk, so PCM frames may straddle sample boundaries.
    The destination is published only once a complete WAV has been closed.
    """
    if type(rate) is not int or not 1 <= rate <= 384000:
        raise ValueError("expected a positive sample rate up to 384000 Hz")
    if type(channels) is not int or not 1 <= channels <= 32:
        raise ValueError("expected 1..32 audio channels")
    if not isinstance(duration, (int, float)) or not 0 < duration <= 3600:
        raise ValueError("duration must be positive and at most 3600 seconds")
    frame_bytes = channels * 2
    limit = math.floor(rate * duration) * frame_bytes
    if not frame_bytes <= limit <= 0xffffffff - 36:
        raise ValueError("requested duration outside PCM WAV size limits")
    path = Path(path)
    if os.path.lexists(path):
        raise FileExistsError(f"refusing to overwrite {path}")
    inbox = queue.Queue(maxsize=128)
    overflow = threading.Event()

    def enqueue(sample):
        try:
            inbox.put_nowait(sample)
        except queue.Full:
            overflow.set()

    chunks = written = 0
    carry = b""
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "recording.wav"
        with wave.open(str(tmp), "wb") as out:
            out.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
            with session.declare_subscriber(topic, enqueue):
                start = time.monotonic()
                deadline = start + duration
                while written < limit and not overflow.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        sample = inbox.get(timeout=remaining)
                    except queue.Empty:
                        break
                    chunks += 1
                    data = carry + sample.payload.to_bytes()
                    count = min(len(data) // frame_bytes * frame_bytes, limit - written)
                    if count:
                        block = data[:count]
                        if sys.byteorder == "big":
                            # wave expects native-endian data and swaps it on big-endian hosts.
                            from array import array
                            samples = array("h", block)
                            samples.byteswap()
                            block = samples.tobytes()
                        out.writeframesraw(block)
                        written += count
                    carry = data[count:] if written < limit else b""
        if overflow.is_set():
            raise RuntimeError("audio queue overflow")
        if not written:
            raise TimeoutError("no complete audio frame received before timeout")
        if carry:
            raise ValueError("partial PCM frame at end of recording")
        os.link(tmp, path)
    frames = written // frame_bytes
    return dict(file=str(path), topic=topic, rate=rate, channels=channels, frames=frames,
                bytes=written, chunks=chunks, duration_s=frames / rate)
