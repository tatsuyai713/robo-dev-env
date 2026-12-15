"""Paired TLS transport for the fixed S1 app slot and SDK telemetry."""
from contextlib import contextmanager
from pathlib import Path
import argparse
import errno
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import signal
import select
import socket
import subprocess
import tempfile
import threading
import time

from mbedtls import tls

if __package__:
    from . import video_options
    from .video_timing import VideoTiming
else:  # The shell CLI also invokes this file directly.
    import video_options
    from video_timing import VideoTiming

SDK_ROOT = Path(__file__).resolve().parents[3]
DEV_ENV = Path('/workspace') if SDK_ROOT == Path('/sdk') else SDK_ROOT.parent / 'dev-env'


def pairing(serial):
    if not re.fullmatch('[A-Za-z0-9_-]+', serial):
        raise ValueError('invalid serial')
    return DEV_ENV/'artifacts/s1-pair'/serial


class RecordStream:
    """Feed one TLS record at a time, including when close_notify arrives with the reply."""
    def __init__(self, raw, context):
        self.raw = raw
        self.buffer = context.wrap_buffers(server_hostname=None)
        while self.buffer._handshake_state is not tls.HandshakeStep.HANDSHAKE_OVER:
            try:
                self.buffer.do_handshake()
                self.flush()
                continue
            except tls.WantWriteError:
                self.flush()
            except tls.WantReadError:
                self.flush()
                self.receive()

    def flush(self):
        while block := self.buffer.peek_outgoing(16384):
            self.raw.sendall(block)
            self.buffer.consume_outgoing(len(block))

    def exact(self, length):
        data = bytearray()
        while len(data)<length:
            block = self.raw.recv(length-len(data))
            if not block:
                raise ConnectionError("S1 disconnected")
            data.extend(block)
        return bytes(data)

    def receive(self):
        header = self.exact(5)
        length = int.from_bytes(header[3:5], 'big')
        if length > 18432:
            raise ValueError("invalid TLS record size")
        self.buffer.receive_from_network(header+self.exact(length))

    def sendall(self, data):
        self.buffer.write(data)
        self.flush()

    def recv(self, size):
        self.receive()
        return self.buffer.read(size)


class Transport:
    def __init__(self, stream):
        self.stream = stream
        self.lock = threading.Lock()
        self.last_read = time.monotonic()

    def request(self, cmd, data=None, *, video_timing=None):
        with self.lock:
            if video_timing is not None:
                video_timing.poll_started()
            if cmd == 'READ':
                self.last_read = time.monotonic()
            self.stream.sendall((cmd+'\n').encode('ascii'))
            if data:
                for i in range(0,len(data),8192):
                    self.stream.sendall(data[i:i+8192])
            result = bytearray()
            limit = 4 * 1024 * 1024 if cmd == 'VIDEO' else 8192
            while len(result) < limit:
                try:
                    chunk = self.stream.recv(16384)
                except tls.WantReadError:
                    continue
                if not chunk:
                    raise ConnectionError('Wi-Fi session disconnected')
                if video_timing is not None and not result:
                    video_timing.first_chunk()
                if len(result) + len(chunk) > limit or b'\n' in chunk[:-1]:
                    raise ValueError('invalid S1 response')
                result.extend(chunk)
                if result.endswith(b'\n'):
                    return result[:-1].decode()
            raise ValueError('invalid S1 response')

    def zenoh_exchange(self, outgoing):
        # One binary record stream, independent of the App log and sensor channels.
        if len(outgoing)>16384:
            raise ValueError("Zenoh chunk too large")
        with self.lock:
            self.stream.sendall(f'ZENOH {len(outgoing)}\n'.encode())
            for i in range(0,len(outgoing),8192):
                self.stream.sendall(outgoing[i:i+8192])
            result=bytearray()
            while True:
                try:
                    chunk=self.stream.recv(16384)
                except tls.WantReadError:
                    continue
                if not chunk:
                    raise ConnectionError('S1 disconnected')
                result.extend(chunk)
                head,sep,data=result.partition(b'\n')
                if len(head)>8:
                    raise ValueError('Invalid Zenoh response')
                if not sep:
                    continue
                if head in (b'WAIT', b'CLOSED'):
                    return head.decode(),b''
                if not head.isdigit() or int(head)>16384 or len(data)>int(head):
                    raise ValueError('Invalid Zenoh frame')
                if len(data)==int(head):
                    return 'DATA',bytes(data)

    def relay_topics(self, done):
        # The App sees a standard loopback Zenoh TCP endpoint. The PC router
        # remains local and the S1 cannot select a different destination.
        port=int(os.environ.get('S1_ROS_PORT','7458'))
        with socket.create_connection(('127.0.0.1',port),timeout=3) as router:
            router.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            outgoing=b''
            while not done.is_set():
                if not outgoing and select.select([router],[],[],0)[0]:
                    outgoing=router.recv(16384)
                    if not outgoing:
                        raise ConnectionError('ROS 2 Zenoh router closed')
                status,incoming=self.zenoh_exchange(outgoing)
                if status=='CLOSED':
                    return
                if status=='WAIT':
                    done.wait(.01)
                    continue
                if incoming:
                    router.sendall(incoming)
                elif not outgoing:
                    done.wait(.003)
                outgoing=b''

    def stream_camera(self, publish, done, size):
        command = 'CAMERA_SMALL_LIVE' if size == video_options.SMALL else 'CAMERA_LIVE'
        self._media(command, 'VIDEO', 'FRAME', 60000, 3610, publish, done)

    def publish_camera(self, frames, publish, done, camera_size=video_options.FULL, vision=None):
        """Poll one bounded camera stream while sharing the TLS session with telemetry."""
        command = video_options.start_command('CAMERA', frames, camera_size, vision)
        kind = 'VISION' if vision else 'FRAME'
        self._media(command, 'VIDEO', kind, frames, 33 + frames / 4, publish, done)

    def publish_pattern(self, frames, publish, done, camera_size=video_options.FULL, vision=None):
        """Request a bounded synthetic stream from the onboard encoder."""
        command = video_options.start_command('PATTERN', frames, camera_size, vision)
        kind = 'VISION' if vision else 'FRAME'
        self._media(command, 'VIDEO', kind, frames, 33 + frames / 4, publish, done)

    def publish_mic(self, seconds, publish, done):
        """Forward stereo signed 16-bit 48 kHz PCM in 10 ms chunks."""
        if type(seconds) is not int or not 1 <= seconds <= 600:
            raise ValueError('expected 1..600 mic seconds')
        self._media(f'MIC {seconds}', 'AUDIO', 'PCM', seconds * 100, 30 + seconds, publish, done)

    def _media(self, start, poll, kind, count, timeout, publish, done):
        if done.is_set():
            return
        reply = self.request(start)
        if reply != 'OK':
            raise RuntimeError(f'{poll} start failed: ' + reply[:128])
        timed = poll == "VIDEO" and isinstance(publish, VideoTiming)
        received = 0
        finished = False
        deadline = time.monotonic() + timeout
        try:
            while not done.is_set():
                if time.monotonic() > deadline:
                    raise TimeoutError(f'{poll} stream timed out')
                if poll == 'VIDEO' and done.wait(.010):
                    return
                # VIDEO/AUDIO bypass the control worker. Keep its 15 s idle
                # deadline alive when using a standalone media diagnostics session.
                if time.monotonic() - self.last_read >= 5:
                    self.request('READ')
                line = self.request(poll, video_timing=publish) if timed else self.request(poll)
                if line == 'WAIT':
                    # A 10 ms delay after each PCM packet would fall behind
                    # real time once Wi-Fi round trip time is added.
                    if poll == 'AUDIO':
                        done.wait(.003)
                    continue
                if line == f'END {count}' and received == count:
                    finished = True
                    return
                if line.startswith('ERR'):
                    raise RuntimeError(f'{poll} failed: ' + line[:128])
                prefix = f'{kind} {received} '
                if received >= count or not line.startswith(prefix):
                    raise RuntimeError(f'Unexpected {poll} reply after {received}/{count} packets')
                data = line[len(prefix):]
                if kind == 'VISION':
                    x, y, score, elapsed, data = data.split(' ', 4)
                    values = (x, y, score)
                    if not all(re.fullmatch(r'[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?', v) and
                               0 <= float(v) <= 1 for v in values):
                        raise ValueError('Invalid normalized bright-region measurement')
                    if not re.fullmatch('[0-9]{1,10}', elapsed) or int(elapsed) > 0xffffffff:
                        raise ValueError('Invalid inference time')
                    metadata = dict(frame_index=received, x=float(x), y=float(y),
                                    confidence=float(score), inference_us=int(elapsed))
                if len(data) % 2 or not re.fullmatch('[0-9a-fA-F]+', data):
                    raise ValueError(f'Invalid {kind} encoding')
                packet = bytes.fromhex(data)
                if kind == 'PCM':
                    if len(packet) != 1920:
                        raise ValueError('Invalid PCM packet size')
                elif not packet.startswith((b'\0\0\1', b'\0\0\0\1')) or len(packet) <= packet.index(1) + 1:
                    raise ValueError('Invalid camera Annex B frame')
                if not done.is_set():
                    if timed:
                        publish.frame_ready()
                    if kind == 'VISION':
                        publish(packet, metadata)
                    else:
                        publish(packet)
                received += 1
        finally:
            if not finished:
                result = self.request(poll + '_STOP')
                if result != 'OK' and done.is_set():
                    raise RuntimeError(f'{poll} stop failed: ' + result[:128])

    def read(self):
        return json.loads(self.request('READ'))

    def frames(self, done):
        while not done.wait(.015):
            for row in json.loads(self.request('MOTION')):
                if row[0] not in ('impact', 'ir_hit') and len(row)==5:
                    row.insert(4,None)
                yield row


@contextmanager
def connection(serial):
    directory = pairing(serial)
    key = (directory/'key').read_bytes()
    if len(key)!=32 or (directory/'key').stat().st_mode & 0o077:
        raise ValueError('invalid pairing key or permissions')
    address = os.environ.get('S1_IP') or (directory/'address').read_text().strip()
    ip = ipaddress.IPv4Address(address)
    if not ip.is_private or ip.is_multicast or ip.is_unspecified:
        raise ValueError('expected a private Wi-Fi address')
    config = tls.TLSConfiguration(
        pre_shared_key=('s1', key), ciphers=('TLS-PSK-WITH-AES-128-GCM-SHA256',),
        lowest_supported_version=tls.TLSVersion.TLSv1_2,
        highest_supported_version=tls.TLSVersion.TLSv1_2,
        validate_certificates=False)  # PSK-only cipher suite, no X.509 on the S1.
    with socket.create_connection((str(ip),38652),timeout=6) as raw:
        raw.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        stream = RecordStream(raw,tls.ClientContext(config))
        yield Transport(stream)


@contextmanager
def wifi_agent(serial, image_hash, *, bench=False):
    if type(bench) is not bool or (bench and image_hash is not None):
        raise ValueError('bench requires an explicit boolean and no user app')
    command='BENCH' if bench else 'SDK'
    if image_hash:
        domain=int(os.environ.get('ROS_DOMAIN_ID','78'))
        if not 0<=domain<=232:
            raise ValueError('Invalid ROS_DOMAIN_ID')
        command=f'RUN {image_hash} {domain}'
    with connection(serial) as agent:
        if agent.request(command) != 'READY':
            raise RuntimeError('app slot mismatch, deploy again' if image_hash else 'S1 session rejected')
        try:
            yield agent
        except BaseException:
            # Still ask the robot to end the session, but report the original failure.
            try:
                agent.request('QUIT')
            except Exception:
                pass
            raise
        if agent.request('QUIT') != 'BYE':
            raise RuntimeError('SDK shutdown failed')


@contextmanager
def ros_bridge(enabled):
    if not enabled:
        yield None
        return
    with tempfile.TemporaryDirectory() as tmp:
        ready = Path(tmp)/'ready'
        env = dict(os.environ, S1_READY_PATH=str(ready))
        env.setdefault('S1_ROS_PORT','7458')
        env.setdefault('ROS_DOMAIN_ID','78')
        print('ROS_DOMAIN_ID='+env['ROS_DOMAIN_ID'], 'S1_ROS_PORT='+env['S1_ROS_PORT'],flush=True)
        proc = subprocess.Popen([SDK_ROOT/'s1','ros2','real'],env=env,start_new_session=True)
        try:
            yield (proc,ready)
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid,signal.SIGTERM)
                    proc.wait(timeout=5)


def cpu_status(serial, *, required=False):
    """Read the boot-time probe without starting or replacing the app."""
    with connection(serial) as agent:
        response = agent.request('CPU_STATUS')
    if response == 'REJECTED':
        if required:
            raise SystemExit('CPU profile not active. Restart the updated S1 and run ./sdk/s1 wifi-status.')
        return 'Legacy Launcher: CPU placement provided by newly built apps only.'
    profile = json.loads(response)
    hw = profile['hw']
    if (profile['uid'],hw['uid'],hw['service']) != (29051,0,'s1_hw'):
        raise SystemExit('Unexpected S1 service identity')
    def cores(mask):
        return ','.join(str(i) for i in range(32) if mask & (1 << i)) or 'unknown'
    summary = f"CPU app={cores(profile['app_mask'])} s1_hw={cores(hw['mask'])}"
    if (profile['app_mask'], profile['app_policy']) != (12,0):
        raise SystemExit(summary+' (app placement not active)')
    if (hw['mask'],hw['policy']) != (16,0):
        return summary+' (hardware helper fallback or manual configuration)'
    return summary+' (automatic)'


def _status_probe(serial, verify_cpu=False):
    with connection(serial) as client:
        result = client.request('STATUS')
        if result != 'S1-WIFI-1 29051':
            raise RuntimeError(result)
    return result, cpu_status(serial, required=verify_cpu)


def _temporary_network_error(exc):
    return isinstance(exc, (ConnectionError, TimeoutError)) or exc.errno in (
        errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ENETDOWN, errno.ENETRESET)


def paired_status(serial, *, verify_cpu=False):
    """Only these read-only probes may be replayed after a network failure."""
    # The setup CLI already polls --verify-cpu while waiting for the launcher.
    delays = () if verify_cpu else (0.25, 0.75)
    for attempt in range(len(delays)+1):
        try:
            return _status_probe(serial, verify_cpu)
        except OSError as exc:
            if not _temporary_network_error(exc) or attempt == len(delays):
                raise
            time.sleep(delays[attempt])


def watch_status(serial, seconds):
    """One read-only probe per cycle. Stop after three consecutive network failures."""
    deadline = time.monotonic() + seconds
    failures = 0
    while time.monotonic() < deadline:
        try:
            result, placement = _status_probe(serial)
        except OSError as exc:
            if not _temporary_network_error(exc):
                raise
            failures += 1
            print(f'Wi-Fi unavailable ({failures}/3): {exc}', flush=True)
            if failures >= 3:
                break
        else:
            if failures:
                print('Wi-Fi reconnected', flush=True)
            failures = 0
            print('TLS paired', result, placement, flush=True)
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(2.0, remaining))
    if failures:
        raise SystemExit('S1 is offline. Check Wi-Fi and the paired IP address.')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['status','deploy','launch','run','gateway'])
    parser.add_argument('serial')
    parser.add_argument('binary',type=Path,nargs='?')
    parser.add_argument('--seconds',type=int,default=300)
    parser.add_argument('--ros2',action='store_true')
    parser.add_argument('--metrics-jsonl',type=Path)
    parser.add_argument('--watch',action='store_true',
                        help='poll status every 2 seconds, stop after 3 consecutive failures')
    parser.add_argument('--verify-cpu',action='store_true',help=argparse.SUPPRESS)
    video_options.add_video_options(parser)
    parser.add_argument('--mic-camera-off',action='store_true',help='stream from the S1 microphone with camera service stopped')
    parser.add_argument('--mic-seconds',type=int,default=2)
    args=parser.parse_args()
    if args.metrics_jsonl and args.action!='gateway':
        parser.error('--metrics-jsonl requires wifi-gateway')
    if args.watch and (args.action!='status' or args.verify_cpu or args.binary):
        parser.error('--watch is only available for wifi-status')
    if not 1 <= args.mic_seconds <= 600 or (args.mic_camera_off and args.action not in ('gateway','launch','run')):
        parser.error('microphone requires gateway, launch or run and 1..600 seconds')
    video_options.check_video_options(parser, args)
    if (args.camera or args.onboard_pattern) and args.action not in ('gateway','launch','run'):
        parser.error('video requires gateway, launch or run')
    slot=pairing(args.serial)/'deployed.sha256'
    if not (slot.parent/'key').is_file():
        parser.error('Pair S1 with ./sdk/s1 setup SERIAL first')
    lock = (slot.parent/'lock').open('a')
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error('Another S1 session or USB backup is in progress')
    os.set_inheritable(lock.fileno(),True)
    if args.action=='run' and not slot.is_file():
        parser.error('No application recorded. Use app-deploy first.')
    if not 1 <= args.seconds <= 3500:
        parser.error('expected 1..3500 seconds')
    if args.action=='status':
        if args.watch:
            try:
                return watch_status(args.serial, args.seconds)
            except KeyboardInterrupt:
                return
        result, placement = paired_status(args.serial, verify_cpu=args.verify_cpu)
        print('TLS paired',result)
        print(placement)
        return
    if args.action in ('deploy','launch'):
        if not args.binary or not 0 < args.binary.stat().st_size <= 32*1024**2:
            parser.error('supply a single ARMv7 executable up to 32 MiB')
        data=args.binary.read_bytes()
        digest=hashlib.sha256(data).hexdigest()
        with connection(args.serial) as client:
            if client.request(f'DEPLOY {len(data)} {digest}',data)!='STORED '+digest:
                raise RuntimeError('device rejected application')
        slot.write_text(digest+'\n')
        print('DEPLOYED',args.binary.name,digest,flush=True)
        if args.action=='deploy':
            return
    elif args.binary:
        parser.error('unexpected binary')
    cmd=[str(SDK_ROOT/'s1'),'gateway',args.serial,'--wifi','--sensors','--hz','20',
         '--seconds',str(args.seconds)]
    if args.action!='gateway':
        digest=slot.read_text().strip() if args.action=='run' else digest
        expected=os.environ.get('S1_EXPECTED_IMAGE')
        if expected and digest != expected:
            parser.error('Another application occupies the S1 slot. Deploy this project again.')
        cmd.extend(['--user-image',digest])
    if args.ros2 or args.action!='gateway':
        cmd.append('--ros2')
    if args.metrics_jsonl:
        cmd.extend(['--metrics-jsonl',str(args.metrics_jsonl)])
    cmd.extend(video_options.video_args(args))
    if args.mic_camera_off:
        cmd.extend(['--mic-camera-off', '--mic-seconds', str(args.mic_seconds)])
    os.execv(cmd[0],cmd)


if __name__=='__main__':
    main()
