"""Finite, USB-only L1860 health agent. ADB remains inside the SDK container."""
from contextlib import contextmanager
from pathlib import Path
import json
import secrets
import select
import os
import subprocess
import time


def check(value, error):
    if not value:
        raise RuntimeError(error)


class Agent:
    def __init__(self, pipe):
        self.pipe = pipe

    def request(self, command):
        self.pipe.stdin.write(command.encode() + b"\n")
        self.pipe.stdin.flush()
        if not select.select([self.pipe.stdout], [], [], 2)[0]:
            raise TimeoutError("S1 agent timeout")
        line = self.pipe.stdout.readline(8192)
        check(line.endswith(b"\n"), "S1 agent disconnected")
        return line.decode().strip()

    def publish_pattern(self, frames, publish, done):
        self._publish_encoder(frames, publish, done, False)

    def publish_camera(self, frames, publish, done):
        self._publish_encoder(frames, publish, done, True)

    def _publish_encoder(self, frames, publish, done, camera):
        # KitKat shell uses a PTY. Hex framing protects binary NALs from CRLF conversion.
        if not 1 <= frames <= 300:
            raise ValueError("expected 1..300 frames")
        cmd = self.encoder_command.copy()
        if camera:
            cmd[cmd.index("timeout")+1] = str(33 + frames//4)
            # Firmware HAL supplies packed NV12 through a private FIFO.
            # Bind only in the verified session directory; no raw recording.
            cmd[-1] = f"""
                cd {self.folder} && chmod 700 encode || exit 1
                [ "$(getprop init.svc.dji_camera)" = stopped ] || exit 2
                umask 077
                fifo=cam_1280x720_NV12.yuv
                busybox mkfifo "$fifo" || exit 3
                trap 'rm -f "$fifo"' EXIT
                busybox timeout -t {28+frames//4} /system/bin/test_cam_hal -r 1280 720 -fps 15 1 -c {frames} -t cam >/dev/null 2>&1 &
                producer=$!
                busybox timeout -t {29+frames//4} /system/bin/sh -c './encode {frames} --stdin-hex < cam_1280x720_NV12.yuv'
                result=$?
                wait "$producer" && [ "$result" = 0 ] && [ -p "$fifo" ] && echo CAMERA_DONE
            """
        else:
            cmd[-1] += f" {frames} --pattern-hex"
        with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as child:
            try:
                for index in range(frames):
                    line = child.stdout.readline(4194304)
                    if done.is_set():
                        return
                    prefix = f"FRAME {index} ".encode()
                    check(line.startswith(prefix) and line.endswith(b"\n"), f"missing frame {index}")
                    packet = bytes.fromhex(line[len(prefix):].decode("ascii"))
                    check(packet.startswith((b"\0\0\1", b"\0\0\0\1")), "invalid Annex B")
                    publish(packet)
                check(child.stdout.readline(64).strip() == f"END {frames}".encode(),
                      "incomplete encoder stream")
                if camera:
                    check(child.stdout.readline(64).strip()==b'CAMERA_DONE', 'camera HAL failed')
                check(child.wait(timeout=3) == 0, "encoder transport failed")
            finally:
                if child.poll() is None:
                    child.kill()

    def frames(self, done):
        pending = b""
        while not done.is_set():
            if not select.select([self.motion], [], [], .1)[0]:
                continue
            chunk = os.read(self.motion.fileno(), 16384)
            check(chunk, "motion stream disconnected")
            pending += chunk
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                check(line.startswith(b"MOTION "), "invalid motion stream")
                yield from json.loads(line[7:])
            check(len(pending)<8192, "motion line too long")

    def read(self):
        return json.loads(self.request("READ"))


@contextmanager
def onboard(serial, *, encoder=False, motion=False, bench=False):
    root = Path(__file__).resolve().parents[3]
    ws = [str(root / "dev-env/scripts/workspace"), "exec", "-T", "s1-adb"]
    adb = ["adb", "-s", serial]

    def call(*args):
        return subprocess.check_output(ws + list(args), text=True, timeout=15).strip()

    def shell(script):
        return call(*adb, "shell", script)

    model = shell("getprop ro.product.model; getprop ro.build.version.sdk; getprop ro.product.cpu.abi")
    check(model.splitlines() == ["L1860", "19", "armeabi-v7a"], "expected S1 L1860 API 19")
    folder = "/data/robot-sdk-test-" + secrets.token_hex(8)
    token = secrets.token_hex(16)
    check(shell(f"umask 077; mkdir {folder} && echo READY") == "READY", "cannot stage agent")
    forward = process = pipe = None
    try:
        call("sh", "-ec", """
            d=$(mktemp -d)
            trap 'rm -f "$d/check"; rmdir "$d"' EXIT
            adb -s "$1" push /apps/legacy/s1_agent "$2/app" >/dev/null
            adb -s "$1" pull "$2/app" "$d/check" >/dev/null
            cmp /apps/legacy/s1_agent "$d/check"
        """, "sh", serial, folder)
        if encoder:
            call("sh", "-ec", """
                d=$(mktemp -d)
                trap 'rm -f "$d/check"; rmdir "$d"' EXIT
                adb -s "$1" push /apps/legacy/s1_encode "$2/encode" >/dev/null
                adb -s "$1" pull "$2/encode" "$d/check" >/dev/null
                cmp /apps/legacy/s1_encode "$d/check"
            """, "sh", serial, folder)
        port = call(*adb, "forward", "tcp:0", "tcp:38651")
        check(port.isdecimal(), "ADB dynamic forward failed")
        forward = "tcp:" + port
        process = subprocess.Popen(ws + adb + ["shell", f"chmod 700 {folder}/app && exec {folder}/app {token}" + (" --bench" if bench else "")],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if motion else None)
        time.sleep(.6)
        # The ADB server and its forwarded loopback socket live in s1-adb.
        pipe = subprocess.Popen(ws + ["bash", "-ec", """
            exec 3<>/dev/tcp/127.0.0.1/$1
            # Forward chunks directly. Bash read on a socket performs a syscall
            # per byte and delays the motion queue while status JSON is in flight.
            cat <&3 &
            reader=$!
            trap 'kill "$reader" 2>/dev/null || :; wait "$reader" || :' EXIT
            cat >&3
        """, "sh", port], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        agent = Agent(pipe)
        agent.motion = process.stdout
        if encoder:
            agent.folder = folder
            agent.encoder_command = ws + ["timeout", "33", *adb, "shell",
                f"chmod 700 {folder}/encode && exec {folder}/encode"]
        check(agent.request("HELLO " + token) == "READY", "agent handshake failed")
        try:
            yield agent
        finally:
            if pipe.poll() is None:
                check(agent.request("QUIT") == "BYE", "agent quit not confirmed")
    finally:
        try:
            if pipe:
                pipe.stdin.close()
                pipe.wait(timeout=4)
            if process:
                if motion:
                    tail,_ = process.communicate(timeout=17)
                    for line in tail.splitlines():
                        if line and not line.startswith(b"MOTION "):
                            print(line.decode(errors="replace"),flush=True)
                else:
                    process.wait(timeout=17)
        finally:
            try:
                if forward:
                    call(*adb, "forward", "--remove", forward)
            finally:
                check(shell(f"rm -f {folder}/app {folder}/encode {folder}/cam_1280x720_NV12.yuv && rmdir {folder} && echo DONE") == "DONE",
                      "check temporary agent directory " + folder)
