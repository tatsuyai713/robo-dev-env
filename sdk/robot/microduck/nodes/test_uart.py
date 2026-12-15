"""PTY emulation of ID 200 and fifteen Protocol 2.0 status senders."""
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import time

IDS = bytes([20,21,22,23,24,30,31,32,33,34,10,11,12,13,14])


def crc(data):
    v = 0
    for byte in data:
        v ^= byte << 8
        for _ in range(8):
            v = ((v << 1) ^ (0x8005 if v & 0x8000 else 0)) & 65535
    return struct.pack("<H", v)


def status(dev, data):
    body = (bytes([85,0]) + data).replace(b"\xff\xff\xfd", b"\xff\xff\xfd\xfd")
    buf = b"\xff\xff\xfd\0" + bytes([dev]) + struct.pack("<H", len(body)+2) + body
    return buf + crc(buf)


def trial(mode, directory):
    master, slave = pty.openpty()
    cmd = [sys.argv[1], "bus", "--port", os.ttyname(slave), "--mount", "zero3", "--steps", "36"]
    drive = mode in ("drive", "fault")
    if drive:
        cmd.append("--bench")
    env = dict(os.environ, LWRCL_IPC_DIR=directory+"/"+mode)
    hold = subprocess.Popen([sys.argv[1],"hold"], env=env) if drive else None
    if hold:
        time.sleep(.1)
    proc = subprocess.Popen(cmd, env=env)
    data = b""
    tick = 0
    writes = []
    torque = 0
    try:
        while proc.poll() is None:
            if not select.select([master], [], [], .1)[0]:
                continue
            data += os.read(master, 4096)
            while len(data) >= 7:
                end = 7 + int.from_bytes(data[5:7], "little")
                if len(data) < end:
                    break
                p,data = data[:end],data[end:]
                assert p[:5] == b"\xff\xff\xfd\0\xfe" and crc(p[:-2]) == p[-2:]
                addr, width = struct.unpack("<HH", p[8:12])
                if p[7] == 0x83:
                    assert drive and p[12:-2:width+1] == IDS
                    assert (addr,width) in [(64,1),(116,4)]
                    if addr == 64:
                        torque = p[13]
                    writes.append((addr,p[13]))
                    continue
                assert p[7] == 0x82
                assert p[12:-2] == (b"\xc8" if addr==124 else b"")+IDS
                if addr==124:
                    tick += 1
                replies = b""
                for dev in p[12:-2]:
                    if addr==124:
                        payload = (struct.pack("<hhh3e",tick,2,3,0,2**-.5,0) if dev==200 else
                                   struct.pack("<hhii",0,5,0,2048))
                    elif addr==144:
                        payload = struct.pack("<HB",74,26)
                    else:
                        payload = bytes([{11:3,64:torque,70:0}[addr]])
                    assert len(payload)==width
                    replies += status(dev,payload)
                if (mode=="crc" and tick==1) or (mode=="fault" and tick==32 and addr==124):
                    replies = replies[:-1]+bytes([replies[-1]^1])
                os.write(master,replies)
        assert (proc.returncode==0) == (mode not in ("crc","fault")), mode
        if drive:
            assert writes[:2]==[(116,0),(64,1)] and writes[-1]==(64,0),writes
        else:
            assert not writes
    finally:
        for child in (hold,proc):
            if child:
                if child.poll() is None:
                    child.kill()
                child.wait()
        os.close(master)
        os.close(slave)


with tempfile.TemporaryDirectory() as d:
    for case in ["monitor","crc"] + (["drive","fault"] if "--native" in sys.argv else []):
        trial(case,d)
