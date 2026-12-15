"""Run independent Native processes, with no inherited IPC or hardware."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

binary = sys.argv[1]
with tempfile.TemporaryDirectory() as folder:
    os.environ["LWRCL_IPC_DIR"] = folder + "/ipc"
    with open(folder + "/trace", "w+") as f:
        rec = subprocess.Popen([binary, "record", "--steps", "36"], stdout=f)
        hold = subprocess.Popen([binary, "hold", "--steps", "30"])
        try:
            time.sleep(.2)
            bus = subprocess.run([binary, "bus", "--steps", "45"], check=True,
                                 stderr=subprocess.PIPE, text=True, timeout=5)
            assert hold.wait(timeout=3) == rec.wait(timeout=3) == 0
            f.seek(0)
            trace = [json.loads(line) for line in f]
            samples = {s["seq"]: s for s in trace if s["topic"].endswith("/sample")}
            goals = [s for s in trace if s["topic"].endswith("/goal")]
            health = [s for s in trace if s["topic"].endswith("/health")]
            assert len(samples) >= 36 and len(goals) >= 24 and health[-1]["writes"] >= 20, bus.stderr
            for g in goals:
                assert g["targets"] == samples[g["seq"]]["joints"]
                assert g["session"] == samples[g["seq"]]["session"]
        finally:
            for p in (rec, hold):
                if p.poll() is None:
                    p.kill()
                p.wait()
