"""Serialize the compiled MuJoCo model as a single canonical MJCF for Isaac."""
from pathlib import Path

import shutil

import mujoco

model_dir = Path("vendor/microduck_rl/src/mjlab_microduck/robot/microduck")
model = mujoco.MjModel.from_xml_path(str(model_dir / "robot_walk.xml"))
output = Path("artifacts/isaac/mjcf")
output.mkdir(parents=True, exist_ok=True)
assets = output / "assets"
# The Isaac importer writes temporary USD layers next to each mesh.
assets.mkdir(exist_ok=True)
for mesh in (model_dir / "assets").glob("*.stl"):
    shutil.copyfile(mesh, assets / mesh.name)
mujoco.mj_saveLastXML(str(output / "microduck.xml"), model)
