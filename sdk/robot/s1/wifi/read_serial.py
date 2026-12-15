"""Read-only hardware SN query, run by the bundled Python on a paired S1."""
import re
import socket
import struct
import time


def crc(data, value, poly):
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (poly if value & 1 else 0)
    return value


def request(seq):
    # DJI Robot.get_sn: common command 0x51, type 1, destination (8,1).
    header = b'\x55\x0e\x04'
    body = header + struct.pack('<BBBHBBBB', crc(header, 0x77, 0x8c),
                                0xc9, 0x28, seq, 0x40, 0, 0x51, 1)
    return body + struct.pack('<H', crc(body, 0x3692, 0x8408))


def decode(frame, seq):
    if (len(frame) < 16 or frame[0] != 0x55 or frame[2] >> 2 != 1
            or (frame[1] | ((frame[2] & 3) << 8)) != len(frame)
            or crc(frame[:3], 0x77, 0x8c) != frame[3]
            or crc(frame[:-2], 0x3692, 0x8408) != struct.unpack('<H', frame[-2:])[0]
            or frame[4:8] != struct.pack('<BBH', 0x28, 0xc9, seq)
            or not frame[8] & 0x80 or frame[9:12] != b'\x00\x51\x00'):
        return None
    length = struct.unpack('<H', frame[12:14])[0]
    value = frame[14:14+length]
    if 16+length <= len(frame) and not any(frame[14+length:-2]) and value.strip(b'0') and re.match(b'^[a-zA-Z0-9]{10,32}\\Z', value):
        return value.decode('ascii').upper()
    return None


def read():
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.bind('\x00/duss/mb/0x906')
        for endpoint in ('0x801', '0x900'):
            seq = int(time.time()*1000) & 65535
            deadline = time.monotonic()+0.5
            try:
                client.settimeout(0.5)
                client.sendto(request(seq), '\x00/duss/mb/'+endpoint)
                while time.monotonic() < deadline:
                    client.settimeout(max(0.001, deadline-time.monotonic()))
                    serial = decode(client.recv(1024), seq)
                    if serial:
                        return serial
            except OSError:
                continue
    return None


if __name__ == '__main__':
    try:
        print(read() or '')
    except OSError:
        print('')
