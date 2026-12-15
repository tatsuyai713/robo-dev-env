"""Check a frozen Isaac goal policy on MuJoCo's actuator model before C++ SIL."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from goal import Mujoco, check_motion


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    run = parser.parse_args().run
    manifest = json.loads((run/"manifest.json").read_text())
    model = Path("vendor/microduck-policies/velstand.onnx")
    if (manifest["backend"] != "isaac" or not manifest["exported"]
            or manifest["walking_sha256"] != sha256(model.read_bytes()).hexdigest()
            or manifest["sha256"] != sha256((run/"policy.npy").read_bytes()).hexdigest()):
        raise ValueError("expected an evaluated Isaac policy and its original walking model")
    weights = np.load(run/"policy.npy", allow_pickle=False)
    check = check_motion(Mujoco(model), weights)
    print("MuJoCo transfer:", json.dumps(check))
    (run/"mujoco-transfer.json").write_text(json.dumps(check, indent=2)+"\n")
    if not check["passed"]:
        manifest["exported"] = False
        updated = run/"manifest.tmp"
        updated.write_text(json.dumps(manifest, indent=2)+"\n")
        updated.replace(run/"manifest.json")
        raise SystemExit("MuJoCo transfer failed. Try a different training seed before C++ SIL.")


if __name__ == "__main__":
    main()
