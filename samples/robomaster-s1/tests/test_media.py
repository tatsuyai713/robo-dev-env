"""Offline receive-only SDK media tests. No Zenoh runtime or device required."""
from io import BytesIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
import threading
import unittest

from robot.s1.media import bridge_media, stream_h264, capture_h264


class MediaTest(unittest.TestCase):
    def setUp(self):
        self.done = threading.Event()
        # Prevent hangs on a missing completion signal in a failing test.
        timer = threading.Timer(2.0, self.done.set)
        timer.start()
        self.addCleanup(timer.cancel)

    def test_independent_streams(self):
        video = iter([None, b"\0\0", b"\0\1\x67", None])
        audio = iter([b"\xff\x7f\x00\x80"])
        output = {}
        lock = threading.Lock()
        paths = ["test/s1/camera/h264", "test/s1/audio/pcm/48000/1"]
        got_audio = threading.Event()

        def read_video(*, timeout, strategy):
            self.assertTrue(got_audio.wait(1))
            self.assertEqual(strategy, "pipeline")
            self.assertEqual(timeout, 0.04)
            return next(video, None)

        def put(key, value):
            self.assertIn(key, paths)
            with lock:
                output.setdefault(key, []).append(value)
                if key == paths[1]:
                    got_audio.set()
                if sum(map(len, output.values())) == 3:
                    self.done.set()

        camera = SimpleNamespace(read_h264_chunk=read_video,
                                 read_audio_frame=lambda timeout: next(audio, None))
        counts = bridge_media(camera, SimpleNamespace(put=put), "test/s1/", self.done, timeout=0.04)
        self.assertEqual(counts, {"video": 2, "audio": 1})
        self.assertEqual(output[paths[0]], [b"\0\0", b"\0\1\x67"])
        self.assertEqual(output[paths[1]], [b"\xff\x7f\x00\x80"])

    def test_receive_only_callback(self):
        chunks = [b"skip\x00", b"\x00\x00", b"\x01\x67a", b"\x00\x00\x01",
                  b"\x68b\x00", b"\x00\x01\x65c"]
        other = object()
        callbacks = [other]

        def on(event, fn):
            self.assertEqual(event, "video")
            callbacks.append(fn)
            for chunk in chunks:
                fn(chunk)

        source = SimpleNamespace(on=on, off=lambda event, fn: callbacks.remove(fn))
        out = BytesIO()
        stats = stream_h264(source, out, seconds=0.02)
        self.assertEqual(out.getvalue(), b"".join(chunks)[4:])
        self.assertEqual([stats[key] for key in ("sps", "pps", "idr")], [1, 1, 1])
        self.assertEqual(callbacks, [other])

    def test_no_video_does_not_publish(self):
        stopped = []
        source = SimpleNamespace(on=lambda event, fn: None,
                                 off=lambda event, fn: stopped.append(event))
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d)/"new.h264"
            with self.assertRaises(TimeoutError):
                capture_h264(source, dest, seconds=1, timeout=.01)
            self.assertEqual(stopped, ["video"])
            self.assertFalse(dest.exists())
            dest.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                capture_h264(source, dest)
            self.assertEqual(dest.read_bytes(), b"keep")

    def test_no_sync(self):
        source = SimpleNamespace(on=lambda event, fn: fn(b"\x00\x00\x01\x65a"),
                                 off=lambda event, fn: None)
        with self.assertRaisesRegex(RuntimeError, "SPS"):
            stream_h264(source, BytesIO(), seconds=.01)

    def test_audio_only(self):
        camera = SimpleNamespace(read_audio_frame=lambda timeout: bytearray(b"\x01\x02"))
        session = SimpleNamespace(put=lambda key, data: self.done.set())
        self.assertEqual(bridge_media(camera, session, "s1", self.done, video=False),
                         {"audio": 1, "video": 0})

    def test_video_only_binary_required(self):
        camera = SimpleNamespace(read_h264_chunk=lambda **kwargs: "text")
        with self.assertRaises(TypeError):
            bridge_media(camera, object(), "s1", self.done, audio=False)

    def test_error_stops_other_reader(self):
        camera = SimpleNamespace(read_h264_chunk=lambda **kwargs: None,
                                 read_audio_frame=lambda timeout: b"\x01\x02")

        def fail(key, data):
            raise OSError("publish failed")

        with self.assertRaisesRegex(OSError, "publish failed"):
            bridge_media(camera, SimpleNamespace(put=fail), "s1", self.done)
        self.assertFalse(self.done.is_set())

    def test_cancelled(self):
        self.done.set()
        camera = SimpleNamespace(read_h264_chunk=self.fail, read_audio_frame=self.fail)
        self.assertEqual(bridge_media(camera, object(), "s1", self.done),
                         {"audio": 0, "video": 0})

    def test_validation(self):
        for kw in ({"audio": False, "video": False}, {"timeout": 0}, {"timeout": float("nan")}):
            with self.assertRaises(ValueError):
                bridge_media(object(), object(), "s1", self.done, **kw)


if __name__ == "__main__":
    unittest.main()
