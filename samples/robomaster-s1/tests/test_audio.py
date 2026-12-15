"""Offline audio recorder tests using a synchronous Zenoh subscriber double."""
from contextlib import contextmanager
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
import wave

from robot.s1.audio import record


class Session:
    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False

    @contextmanager
    def declare_subscriber(self, topic, callback):
        self.topic = topic
        try:
            for chunk in self.chunks:
                callback(SimpleNamespace(payload=SimpleNamespace(to_bytes=lambda data=chunk: data)))
            yield
        finally:
            self.closed = True


class AudioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sample.wav"

    def test_stereo_fragmentation(self):
        data = struct.pack("<4h", -32768, 32767, 0, -1)
        session = Session([data[:1], data[1:6], data[6:]])
        stats = record(session, "pcm", self.path, .02)
        self.assertTrue(session.closed)
        self.assertEqual(session.topic, "pcm")
        self.assertEqual(stats["frames"], 2)
        with wave.open(str(self.path), "rb") as audio:
            self.assertEqual(audio.getparams()[:4], (2, 2, 48000, 2))
            self.assertEqual(audio.readframes(2), data)

    def test_mono_duration_limit(self):
        data = bytes(range(48))
        stats = record(Session([data]), "pcm", self.path, .002, rate=8000, channels=1)
        self.assertEqual(stats["duration_s"], .002)
        with wave.open(str(self.path), "rb") as audio:
            self.assertEqual(audio.getparams()[:4], (1, 2, 8000, 16))
            self.assertEqual(audio.readframes(17), data[:32])

    def test_no_output_on_failure(self):
        for chunks, error in (([], TimeoutError), ([b"a"], TimeoutError),
                              ([b"12345"], ValueError), ([b"abcd"] * 129, RuntimeError)):
            with self.subTest(error=error), self.assertRaises(error):
                record(Session(chunks), "pcm", self.path, .01)
            self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_exclusive(self):
        self.path.write_bytes(b"old")
        with self.assertRaises(FileExistsError):
            record(Session([bytes(4)]), "pcm", self.path, .01)
        self.assertEqual(self.path.read_bytes(), b"old")

    def test_invalid_format(self):
        for args in ((0,), (float("nan"),), (.1, 0), (.1, 48000, 0), (3600, 384000, 32)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                record(Session([]), "pcm", self.path, *args)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
