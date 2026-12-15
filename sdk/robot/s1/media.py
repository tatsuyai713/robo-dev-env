"""Forward existing SDK media queues into a caller-owned Zenoh session."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import os
from pathlib import Path
import queue
import re
import select
import subprocess
import tempfile
import threading
import time


@contextmanager
def _video_source(source):
    """Use an SDK/LAB Robot callback, or a binary input pipe from that process."""
    if not (hasattr(source, "on") and hasattr(source, "off")):
        fd = source.fileno()

        def read(timeout):
            if not select.select([fd], [], [], timeout)[0]:
                return None
            return os.read(fd, 65536)

        yield read
        return

    # Both references emit H.264 fragments as 'video'. No stream setup,
    # resolution changes, or competing reads on the application's own queue.
    inbox = queue.Queue(maxsize=256)
    failed = threading.Event()

    def receive(data):
        if not isinstance(data, (bytes, memoryview, bytearray)) or len(data) > 65536:
            failed.set()
        elif data:
            try:
                inbox.put_nowait(bytes(data))
            except queue.Full:
                failed.set()

    def read(timeout):
        if failed.is_set():
            raise RuntimeError("SDK video queue overflow or invalid fragment")
        try:
            return inbox.get(timeout=timeout)
        except queue.Empty:
            return None

    source.on("video", receive)
    try:
        yield read
    finally:
        source.off("video", receive)


def stream_h264(robot, output, *, seconds=10.0, timeout=3.0):
    """Copy an existing SDK/LAB Robot video feed to a binary writer.

    The caller must already be receiving H.264. A raw pipe can also supply
    input. Write starts at the first SPS. Only ordered Annex B headers are
    checked here; capture_h264 also tests decoding before publishing a file.
    """
    if not (0 < seconds <= 3600 and 0 < timeout <= 60):
        raise ValueError("expected seconds in (0,3600] and timeout in (0,60]")
    nal = re.compile(rb"\x00\x00\x00?\x01([\x00-\x7f])")
    carry = b""
    total = received = sps = pps = idr = 0
    with _video_source(robot) as read:
        last = start = time.monotonic()
        while True:
            now = time.monotonic()
            remaining = min(start + seconds, last + timeout) - now
            if remaining <= 0:
                if last + timeout < start + seconds:
                    raise TimeoutError("no live H.264 data; verify the existing application's video feed")
                break
            block = read(remaining)
            if block is None:
                continue
            if not block:  # EOF on a binary pipe
                break
            last = time.monotonic()
            received += len(block)
            data = carry + block
            offset = len(carry) if sps else None
            for match in nal.finditer(data):
                if match.end() <= len(carry):
                    continue
                kind = match[1][0] & 31
                if kind == 7:
                    if not sps:
                        offset = match.start()
                    sps += 1
                elif kind == 8 and sps:
                    pps += 1
                elif kind == 5 and pps:
                    idr += 1
            if offset is not None:
                payload = data[offset:]
                if output.write(payload) != len(payload):
                    raise OSError("short video write")
                total += len(payload)
                output.flush()
            carry = data[-4:]
    if not idr:
        raise RuntimeError("no ordered H.264 SPS/PPS/IDR received from the active source")
    return dict(received_bytes=received, bytes=total, sps=sps, pps=pps, idr=idr)


def capture_h264(robot, path, *, seconds=10.0, timeout=3.0):
    """Exclusively publish an Annex B recording after FFmpeg decodes a frame."""
    path = Path(path)
    if os.path.lexists(path):
        raise FileExistsError(f"refusing to overwrite {path}")
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "capture.h264"
        with tmp.open("xb") as output:
            stats = stream_h264(robot, output, seconds=seconds, timeout=timeout)
        result = subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-f", "h264",
            "-i", str(tmp), "-frames:v", "1", "-f", "framemd5", "-"
        ], stdout=subprocess.PIPE, timeout=15, check=True)
        if not re.search(rb"(?m)^0,\s*", result.stdout):
            raise RuntimeError("no decodable H.264 frame")
        os.link(tmp, path)
    return dict(stats, file=str(path), first_frame_decoded=True)


def bridge_media(camera, session, prefix, done, *, video=True, audio=True, timeout=0.05):
    """Forward H.264 fragments and 48 kHz mono S16_LE PCM until done is set.

    Supply a connected SDK camera, a Zenoh session and a threading.Event.
    The caller owns connection, streaming state and subscriber readiness.
    Only one consumer should drain each SDK queue. Counts are submitted
    chunks, not decoded frames or confirmed deliveries. Read and publish
    errors stop both workers and propagate to the caller.
    """
    if not video and not audio:
        raise ValueError("select video, audio or both")
    if not isinstance(timeout, (int, float)) or not 0 < timeout <= 1:
        raise ValueError("timeout must be in (0, 1] seconds")
    prefix = prefix.rstrip("/")
    if not prefix or prefix.startswith("/") or "//" in prefix or "*" in prefix:
        raise ValueError("expected a concrete Zenoh prefix")
    streams = {}
    if video:
        # H.264 NAL units can span multiple chunks. Do not skip to newest.
        streams["video"] = (camera.read_h264_chunk, "/camera/h264", {"strategy": "pipeline"})
    if audio:
        streams["audio"] = (camera.read_audio_frame, "/audio/pcm/48000/1", {})
    counts = {"video": 0, "audio": 0}
    cancelled = threading.Event()

    def forward(read, suffix, kwargs):
        topic = prefix + suffix
        count = 0
        while not done.is_set() and not cancelled.is_set():
            data = read(timeout=timeout, **kwargs)
            if done.is_set() or cancelled.is_set():
                break
            if data is None:
                cancelled.wait(0.001)
                continue
            if not isinstance(data, (bytes, bytearray, memoryview)):
                raise TypeError(f"{topic}: expected binary SDK media")
            if data:
                session.put(topic, bytes(data))
                count += 1
        return count

    with ThreadPoolExecutor(max_workers=len(streams), thread_name_prefix="s1-media") as pool:
        try:
            tasks = {pool.submit(forward, *spec): name for name, spec in streams.items()}
            for task in as_completed(tasks):
                counts[tasks[task]] = task.result()
        finally:
            cancelled.set()
    return counts
