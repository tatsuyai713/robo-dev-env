"""Offline speaker protocol and media tests. No pairing or robot required."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext, redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

from robot.s1 import speaker


class Fake:
    def __init__(self, fail=None):
        self.fail = fail
        self.commands = []

    def request(self, command):
        self.commands.append(command)
        return "ERR -3" if command.split()[0] == self.fail else "OK"


class SpeakerTest(unittest.TestCase):
    def test_wifi_session(self):
        agent = Fake()
        with TemporaryDirectory() as root:
            directory = Path(root)
            (directory / "key").touch()
            with patch("robot.s1.wifi.client.pairing", return_value=directory), \
                    patch("robot.s1.wifi.client.wifi_agent", return_value=nullcontext(agent)), \
                    patch("sys.argv", ["speaker", "test", "volume", "10"]), \
                    redirect_stdout(StringIO()):
                speaker.main()
        self.assertEqual(agent.commands, ["SENSORS", "VOLUME 10"])

    @patch.object(speaker, "clips", return_value=[(b"a", .1), (b"b", .2)])
    def test_wait_for_last_and_stop_once(self, clips):
        agent = Fake()
        waits = []
        self.assertEqual(speaker.play(agent, "test", wait=waits.append), 2)
        self.assertAlmostEqual(waits[3], .15)
        self.assertAlmostEqual(waits[-1], .25)
        self.assertEqual(agent.commands[-1], "SPK_STOP")
        self.assertEqual(agent.commands.count("SPK_STOP"), 1)

    @patch.object(speaker, "clips", return_value=[(b"a", .1)])
    def test_error_stops_once(self, clips):
        agent = Fake("SPK_END")
        with self.assertRaisesRegex(RuntimeError, "SPK_END"):
            speaker.play(agent, "test", wait=lambda seconds: None)
        self.assertNotIn("SPK_PLAY", agent.commands)
        self.assertEqual(agent.commands[-1], "SPK_STOP")
        self.assertEqual(agent.commands.count("SPK_STOP"), 1)

    @patch.object(speaker, "clips", return_value=[(b"a", .1)])
    def test_interrupt_stops_once(self, clips):
        agent = Fake()

        def interrupt(seconds):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            speaker.play(agent, "test", wait=interrupt)
        self.assertEqual(agent.commands[-1], "SPK_STOP")
        self.assertEqual(agent.commands.count("SPK_STOP"), 1)

    @patch.object(speaker, "clips", return_value=[(b"a", .1)])
    def test_stop_during_active_cli(self, clips):
        agent = Fake()
        with TemporaryDirectory() as root, ThreadPoolExecutor(max_workers=1) as pool:
            directory = Path(root)
            (directory / "key").touch()
            with (directory / "lock").open("a") as lock, redirect_stdout(StringIO()):
                speaker.fcntl.flock(lock, speaker.fcntl.LOCK_EX)
                with patch("robot.s1.wifi.client.pairing", return_value=directory), \
                        patch("robot.s1.wifi.client.wifi_agent") as connect, \
                        patch("sys.argv", ["speaker", "test", "stop"]):
                    with speaker._player(directory) as wait:
                        task = pool.submit(speaker.main)
                        speaker.play(agent, "test", wait=wait)
                    task.result(timeout=2)
                    connect.assert_not_called()
            self.assertFalse((directory / "speaker.sock").exists())
        self.assertEqual(agent.commands[-1], "SPK_STOP")
        self.assertEqual(agent.commands.count("SPK_STOP"), 1)

    def test_volume_stop(self):
        agent = Fake()
        for value in (-1, 81, True, "3", 5.1):
            with self.assertRaises(ValueError):
                speaker.set_volume(agent, value)
        speaker.set_volume(agent, 0)
        speaker.set_volume(agent, 80)
        speaker.stop(agent)
        self.assertEqual(agent.commands, ["VOLUME 0", "VOLUME 80", "SPK_STOP"])

    @patch.object(speaker.time, "sleep")
    def test_upload(self, sleep):
        data = bytes(range(190)) * 11
        agent = Fake()
        speaker.upload(agent, data)
        self.assertEqual(agent.commands, [
            "SPK_BEGIN 3 2090", "SPK_DATA 0 " + data[:960].hex(),
            "SPK_DATA 1 " + data[960:1920].hex(), "SPK_DATA 2 " + data[1920:].hex(),
            "SPK_END " + hashlib.md5(data, usedforsecurity=False).hexdigest(), "SPK_PLAY"])
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [.055, .006, .006, .055, .107])

    @patch.object(speaker.time, "sleep")
    def test_rejected_data_is_never_played(self, sleep):
        agent = Fake("SPK_DATA")
        for data in (b"", bytes(65536)):
            with self.assertRaises(ValueError):
                speaker.upload(agent, data)
        with self.assertRaisesRegex(RuntimeError, "SPK_DATA"):
            speaker.upload(agent, bytes(1500))
        self.assertEqual(len(agent.commands), 2)
        self.assertNotIn("SPK_PLAY", agent.commands)

    @patch.object(speaker.time, "sleep")
    def test_file_resampling_and_split(self, sleep):
        import av
        agent = Fake()
        with TemporaryDirectory() as root:
            path = Path(root) / "test.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setparams((2, 2, 44100, 0, "NONE", ""))
                wav.writeframes(bytes(44100 * 4 * 5))
            self.assertEqual(speaker.play(agent, path, volume=12), 2)
        self.assertEqual(agent.commands[0], "VOLUME 12")
        self.assertEqual(agent.commands.count("SPK_PLAY"), 2)
        packets = b""
        for command in agent.commands:
            if command.startswith("SPK_DATA"):
                packets += bytes.fromhex(command.split()[2])
            if command == "SPK_PLAY":
                break
        decoder = av.CodecContext.create("opus", "r")
        decoder.layout = "mono"
        decoder.sample_rate = 48000
        decoded = 0
        while packets:
            size = int.from_bytes(packets[:2], "little")
            self.assertTrue(0 < size <= len(packets) - 2)
            frames = decoder.decode(av.Packet(packets[2:2 + size]))
            decoded += sum(frame.samples for frame in frames)
            packets = packets[2 + size:]
        self.assertAlmostEqual(decoded / 48000, 4.8, delta=.021)


if __name__ == "__main__":
    unittest.main()
