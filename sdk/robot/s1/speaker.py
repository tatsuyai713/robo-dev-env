"""Transfer local audio through the paired S1 Launcher to the stock speaker."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import select
import socket
import time

RATE = 12000
FRAME = 240  # 20 ms of mono S16
CLIP = 240 * FRAME  # S1 intercom slot, 4.8 seconds per upload
BLOCK = 960


def _encode(pcm):
    """Return length-prefixed Opus packets, without an Ogg container."""
    import av
    codec = av.CodecContext.create("libopus", "w")
    codec.sample_rate = RATE
    codec.layout = "mono"
    codec.format = "s16"
    codec.bit_rate = 10000
    codec.options = {"application": "voip", "frame_duration": "20", "vbr": "on"}
    data = bytearray()
    for offset in range(0, len(pcm), FRAME * 2):
        frame = av.AudioFrame(format="s16", layout="mono", samples=FRAME)
        frame.sample_rate = RATE
        frame.planes[0].update(pcm[offset:offset + FRAME * 2].ljust(FRAME * 2, b"\0"))
        for packet in codec.encode(frame):
            data.extend(packet.size.to_bytes(2, "little"))
            data.extend(bytes(packet))
    for packet in codec.encode(None):
        data.extend(packet.size.to_bytes(2, "little"))
        data.extend(bytes(packet))
    return bytes(data)


def clips(file):
    """Decode only the first audio track, retaining at most one pending clip."""
    import av
    from itertools import chain
    path = Path(file).expanduser()
    if not path.is_file():
        raise FileNotFoundError(path)
    with av.open(str(path.resolve())) as source:
        if not source.streams.audio:
            raise ValueError("file contains no audio track")
        resample = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        pcm = bytearray()
        for frame in chain(source.decode(audio=0), (None,)):
            for out in resample.resample(frame):
                pcm.extend(memoryview(out.planes[0])[:out.samples * 2])
                while len(pcm) >= CLIP * 2:
                    yield _encode(pcm[:CLIP * 2]), CLIP / RATE
                    del pcm[:CLIP * 2]
        if pcm:
            yield _encode(pcm), len(pcm) / (2 * RATE)


def _request(agent, command):
    reply = agent.request(command)
    if reply != "OK":
        raise RuntimeError(f"{command.split()[0]} failed on S1: {reply}")


def set_volume(agent, value):
    if type(value) is not int or not 0 <= value <= 80:
        raise ValueError("S1 volume must be an integer from 0 to 80")
    _request(agent, f"VOLUME {value}")


def stop(agent):
    _request(agent, "SPK_STOP")


def upload(agent, data, *, wait=None):
    """Upload a single encoded clip. The MD5 field is required by the S1 protocol."""
    if not 1 <= len(data) <= 65535:
        raise ValueError("expected 1..65535 encoded bytes")
    wait = wait or time.sleep
    count = (len(data) + BLOCK - 1) // BLOCK
    digest = hashlib.md5(data, usedforsecurity=False).hexdigest()
    _request(agent, f"SPK_BEGIN {count} {len(data)}")
    wait(.055)
    for index in range(count):
        if index:
            wait(.006)
        payload = data[index * BLOCK:(index + 1) * BLOCK]
        _request(agent, f"SPK_DATA {index} {payload.hex()}")
    wait(.055)
    _request(agent, f"SPK_END {digest}")
    wait(.107)
    _request(agent, "SPK_PLAY")


def play(agent, file, volume=None, *, wait=None):
    """Wait for each clip, then request stop on return, error or interruption."""
    wait = wait or time.sleep
    count = 0
    try:
        for data, duration in clips(file):
            if not count and volume is not None:
                set_volume(agent, volume)
            upload(agent, data, wait=wait)
            count += 1
            wait(duration + .050)
        if not count:
            raise ValueError("empty audio track")
        return count
    finally:
        stop(agent)


class _Cancelled(Exception):
    pass


@contextmanager
def _player(directory):
    """A local stop request wakes the player without interrupting TLS reads."""
    path = directory / "speaker.sock"
    with socket.socket(socket.AF_UNIX) as server:
        # We own the S1 lock, so an existing socket belongs to a crashed player.
        path.unlink(missing_ok=True)
        server.bind(str(path))
        client = None
        try:
            os.chmod(path, 0o600)
            server.listen(1)

            def wait(seconds):
                nonlocal client
                if select.select([server], [], [], seconds)[0]:
                    client, _ = server.accept()
                    raise _Cancelled

            yield wait
        except _Cancelled:
            # play() has already completed its finally block, including SPK_STOP.
            client.sendall(b"OK")
            print("Stopped")
        finally:
            if client is not None:
                client.close()
            path.unlink(missing_ok=True)


def _cancel_player(directory):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(8)
        try:
            client.connect(str(directory / "speaker.sock"))
        except (FileNotFoundError, ConnectionRefusedError):
            return False
        if client.recv(2, socket.MSG_WAITALL) != b"OK":
            raise RuntimeError("Player did not confirm stop")
        return True


def main():
    from .wifi.client import pairing, wifi_agent
    parser = argparse.ArgumentParser(prog="sdk/s1 speaker")
    parser.add_argument("serial")
    commands = parser.add_subparsers(dest="action", required=True)
    audio = commands.add_parser("play", help="upload and play a local audio file")
    audio.add_argument("file", type=Path)
    audio.add_argument("--volume", type=int, metavar="0..80")
    commands.add_parser("volume").add_argument("volume", type=int, metavar="0..80")
    commands.add_parser("stop")
    args = parser.parse_args()
    if getattr(args, "volume", None) is not None and not 0 <= args.volume <= 80:
        parser.error("S1 volume must be an integer from 0 to 80")
    if args.action == "play" and not args.file.expanduser().is_file():
        parser.error(f"Audio file unavailable: {args.file}")
    try:
        directory = pairing(args.serial)
        if not (directory / "key").is_file():
            parser.error("Pair S1 with ./sdk/s1 setup SERIAL first")
        with (directory / "lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if args.action == "stop" and _cancel_player(directory):
                    print("OK")
                    return
                parser.error("Another S1 session is active.")
            with wifi_agent(args.serial, None) as agent:
                _request(agent, "SENSORS")
                if args.action == "volume":
                    set_volume(agent, args.volume)
                elif args.action == "stop":
                    stop(agent)
                else:
                    try:
                        with _player(directory) as wait:
                            count = play(agent, args.file, args.volume, wait=wait)
                            print(f"Submitted {count} clip(s)")
                    except KeyboardInterrupt:
                        raise SystemExit(130)
                    return
                print("OK")
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
