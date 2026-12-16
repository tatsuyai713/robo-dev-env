"""Host integration check with the SDK venv. Never connect to a robot."""
import multiprocessing as mp
from pathlib import Path
import socket
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'tools'))
import s1_project_device as device
try:
    import zenoh
except ImportError:
    zenoh = None


def session(options):
    zenoh.init_log_from_env_or("warn")
    cfg = zenoh.Config()
    for opt in options.split(';'):
        key, value = opt.split('=', 1)
        cfg.insert_json5(key, value)
    return zenoh.open(cfg)


def publish(role, port, ready, done):
    options = device.publisher_config(role).replace('0.0.0.0', '127.0.0.1')
    options = options.replace(str(device.PUBLISHERS[role]), str(port))
    with session(options) as peer:
        publisher = peer.declare_publisher('test/s1/image')
        ready.set()
        while not done.wait(.05):
            publisher.put(bytes(1280*720*3//2))


class Shm(unittest.TestCase):
    def test_ports(self):
        self.assertEqual(len(set(device.PUBLISHERS.values())), 4)
        for role, port in device.PUBLISHERS.items():
            cfg = device.publisher_config(role)
            self.assertIn(':%d"' % port, cfg)
            self.assertNotIn('connect/endpoints=', cfg)
            self.assertIn('transport/shared_memory/enabled=true', cfg)

    @unittest.skipUnless(zenoh and hasattr(zenoh.ZBytes,'as_shm'), 'Zenoh SHM bindings required')
    def test_camera_to_user_process(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        ctx = mp.get_context('spawn')
        ready, done = ctx.Event(), ctx.Event()
        proc = ctx.Process(target=publish,args=('s1_camera',port,ready,done))
        proc.start()
        try:
            self.assertTrue(ready.wait(8))
            with session(device.config(0,[port])) as peer:
                sub = peer.declare_subscriber('test/s1/image')
                deadline = time.monotonic()+8
                while time.monotonic()<deadline:
                    sample = sub.try_recv()
                    if sample is not None:
                        self.assertEqual(len(sample.payload),1382400)
                        if sample.payload.as_shm() is None:
                            continue
                        break
                    time.sleep(.02)
                else:
                    self.fail('No SHM camera sample')
        finally:
            done.set()
            proc.join(4)
            if proc.is_alive():
                proc.kill()
                proc.join()


if __name__ == '__main__':
    unittest.main()
