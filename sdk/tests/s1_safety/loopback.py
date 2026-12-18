"""Exercise the production TLS client and dedicated stop listener on localhost."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'robot/s1/wifi'))
import client
from mbedtls.exceptions import TLSError

connect = socket.create_connection
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    for name in ['key', 'wrong']:
        (folder/name).write_bytes(os.urandom(32))
        (folder/name).chmod(0o600)
    (folder/'address').write_text('127.0.0.1')
    server = subprocess.Popen([sys.argv[1], folder/'key', folder/'wrong'], text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        port = int(server.stdout.readline())
        def local(address, timeout):
            assert address == ('127.0.0.1', 38653)
            return connect(('127.0.0.1', port), timeout)
        def request(command):
            with patch.object(client, 'pairing', return_value=folder), patch.object(socket, 'create_connection', local):
                with client.connection('test', safety=True) as channel:
                    return channel.request(command)
        assert request('STOP_STATUS') == 'CLEAR'
        assert request('BENCH_KEEP') == 'REJECTED'
        original = (folder/'key').read_bytes()
        (folder/'key').write_bytes((folder/'wrong').read_bytes())
        try:
            request('ESTOP')
        except (TLSError, OSError, RuntimeError):
            pass
        else:
            raise AssertionError('Bad PSK accepted')
        (folder/'key').write_bytes(original)
        assert request('STOP_STATUS') == 'CLEAR'
        assert request('ESTOP') == 'LATCHED'
        assert server.stdout.readline().strip() == 'stopped'
        assert request('STOP_STATUS') == 'LATCHED'
        assert request('RESET_STOP') == 'CLEAR'
        server.stdin.write('q')
        server.stdin.flush()
        assert server.wait(timeout=3) == 0
        print('Telemetry authentication and TLS stop latch OK')
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()
