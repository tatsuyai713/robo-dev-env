"""One producer per workspace for shared /microduck topics."""
from contextlib import contextmanager
import fcntl
import os


@contextmanager
def telemetry_session():
    # run-microduck already holds this descriptor before launching rosbag2.
    fd = os.environ.get("MICRODUCK_LOCK_FD")
    with (os.fdopen(int(fd), "a", closefd=False) if fd else
          open("/robo-dev-env/dev-env/artifacts/.microduck.lock", "a")) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("ほかの Microduck の SIM か記録（duck sim、duck demo、duck record など）が動いています。終わってからもう一度実行してください") from None
        yield
