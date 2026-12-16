"""Check the read-only viewer endpoint without causing a failed handshake."""
import os


def check_websocket(sock, host, port):
    # Complete an RFC 6455 upgrade and close instead of dropping a half-open client.
    import base64
    import hashlib
    key = base64.b64encode(os.urandom(16)).decode()
    request = (f'GET / HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: Upgrade\r\n'
               f'Upgrade: websocket\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n'
               'Sec-WebSocket-Protocol: foxglove.websocket.v1, foxglove.sdk.v1\r\n\r\n')
    sock.settimeout(2)
    sock.sendall(request.encode())
    response = b''
    while b'\r\n\r\n' not in response:
        block = sock.recv(4096)
        if not block or len(response) > 16384:
            raise RuntimeError('Incomplete WebSocket upgrade')
        response += block
    expected = base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
    if not response.startswith(b'HTTP/1.1 101 ') or expected not in response.split(b'\r\n\r\n')[0]:
        raise RuntimeError('Unexpected Foxglove WebSocket response: '+repr(response[:260]))
    sock.sendall(b'\x88\x80'+os.urandom(4))
    while sock.recv(4096):
        pass
