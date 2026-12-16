"""Loopback-only decoder for the KDE browser. One Annex B access unit per request."""
import re
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import av

streams = {}
lock = threading.Lock()


class DecoderServer(ThreadingHTTPServer):
    def service_actions(self):
        with lock:
            expire()


def expire():
    now = time.monotonic()
    for name, (last, _) in list(streams.items()):
        if now - last > 30:
            del streams[name]


def decode(key, packet):
    if key not in streams:
        if len(streams) >= 8:
            raise ValueError("too many streams")
        hw = av.codec.hwaccel.HWAccel("cuda", allow_software_fallback=False)
        codec = av.CodecContext.create("h264", "r", hwaccel=hw)
        codec.thread_count = 1
    else:
        codec = streams[key][1]
    frames = codec.decode(av.Packet(packet))
    if not codec.is_hwaccel or len(frames) != 1:
        raise ValueError("requires low-latency NVDEC output")
    frame = frames[0]
    if frame.format.name != "nv12":
        raise ValueError("expected NV12")
    if key not in streams:
        print(f"NVDEC H.264 {frame.width}x{frame.height}", flush=True)
    streams[key] = time.monotonic(), codec
    return struct.pack(">II", frame.width, frame.height) + frame.to_ndarray().tobytes()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 5

    def log_request(self, *args):
        pass

    def do_POST(self):
        origin = self.headers.get("Origin")
        length = self.headers.get("Content-Length", "")
        if (origin not in ("https://gateway:8080", "https://gateway:8081")
                or self.headers.get("Host") != "127.0.0.1:19574"
                or not re.fullmatch(r"/[a-f0-9-]{36}", self.path)
                or not re.fullmatch(r"[0-9]{1,7}", length) or not 0 < int(length) <= 4194304):
            self.send_error(403)
            return
        packet = self.rfile.read(int(length))
        with lock:
            try:
                body = decode(self.path, packet)
            except (ValueError, RuntimeError, av.FFmpegError) as exc:
                streams.pop(self.path, None)
                self.log_error("%s", exc)
                body = b""
        self.send_response(200 if body else 422)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    with DecoderServer(("127.0.0.1", 19574), Handler) as server:
        server.serve_forever()
