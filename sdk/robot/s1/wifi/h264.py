"""Decode complete Annex B access units, resynchronizing at the next SPS."""
import av
import re


class Decoder:
    def __init__(self):
        self.codec = None

    def decode(self, msg):
        if msg.format != 'h264':
            raise ValueError('Expected H.264, got '+msg.format)
        data = bytes(msg.data)
        if self.codec is None:
            if not re.search(b'\\x00\\x00\\x01[\\x07\\x27\\x47\\x67]',data):
                return None
            self.codec = av.CodecContext.create('h264', 'r')
            self.codec.thread_count = 2
            self.codec.thread_type = 'SLICE'
        try:
            frames = self.codec.decode(av.Packet(data))
        except av.error.FFmpegError:
            self.codec = None
            raise
        return frames[0] if frames else None
