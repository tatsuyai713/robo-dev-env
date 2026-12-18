"""Project operations over the selected S1's authenticated TLS session."""
from contextlib import contextmanager
import fcntl
import json
import sys

if __package__:
    from . import units
else:
    import units


def connection(uid):
    sys.path.append(str(units.DEV_ENV/'artifacts/s1-venv/lib'/('python%d.%d' % sys.version_info[:2])/'site-packages'))
    if __package__:
        from .client import connection as connect
    else:
        from client import connection as connect
    return connect(uid)


@contextmanager
def locked(uid):
    pair = units.ROOT/uid
    with (pair/'lock').open('a') as lock, (pair/'projects.lock').open('a') as apps:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(apps, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def result(text):
    reply = json.loads(text)
    if not isinstance(reply, dict):
        raise ValueError('Invalid app manager response')
    if 'error' in reply:
        raise RuntimeError(reply['error'])
    return reply


def request(agent, action, name, arg=0, payload=b''):
    if len(payload)>64*1024*1024:
        raise ValueError('S1 bundle exceeds 64 MiB')
    if agent.request('APP1') != 'READY':
        raise RuntimeError('S1 が Wi-Fi 配布に対応していません。USB で s1 setup を実行し、機体を再起動してください。')
    agent.stream.raw.settimeout(60)
    return result(agent.request(f'{len(payload)} {action} {name} {arg}', payload))


class TemporaryApp:
    def __init__(self, agent):
        self.agent = agent
        self.code = None
        self.output = ''

    def log(self):
        return self.output

    def poll(self, cancel=False):
        if self.code is None:
            reply = result(self.agent.request('CANCEL' if cancel else 'POLL'))
            if reply.get('running') is True and not cancel:
                return None
            if type(reply.get('exit')) is not int or not isinstance(reply.get('log'), str):
                raise RuntimeError('Missing Wi-Fi cleanup receipt')
            self.code, self.output = reply['exit'], reply['log']
        return self.code


@contextmanager
def launch(uid, name, payload, prepare):
    with locked(uid):
        port = 0
        if prepare:
            with connection(uid) as agent:
                port = request(agent, 'port', name)['port']
            if type(port) is not int or not 17678 <= port <= 65535:
                raise ValueError('Invalid Wi-Fi project port')
            prepare(port, None)
        temporary = payload is not None
        if temporary:
            with connection(uid) as agent:
                request(agent, 'deploy', name, 2, payload)
        try:
            with connection(uid) as agent:
                ready = request(agent, 'supervised', name, port)
                agent.stream.raw.settimeout(6)
                app = TemporaryApp(agent)
                try:
                    if not 17678 <= ready['ready'] <= 65535 or (port and ready['ready'] != port):
                        raise ValueError('Unexpected Wi-Fi project port')
                    print('S1 Wi-Fi app', name, 'started on', uid, flush=True)
                    yield app
                finally:
                    app.poll(cancel=True)
        finally:
            if temporary:
                with connection(uid) as agent:
                    request(agent,'remove',name)
            print('S1 Wi-Fi app', name, 'removed' if temporary else 'stopped', flush=True)
