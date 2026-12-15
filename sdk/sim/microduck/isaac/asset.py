"""Shared USD articulation settings for Isaac Sim and the Microduck PPO task."""
import os
from pathlib import Path
from xml.etree import ElementTree

import isaaclab.sim as sim_utils
from isaaclab.actuators import ImplicitActuatorCfg
from isaaclab.assets import ArticulationCfg

MODEL = Path("/robot-microduck/src/mjlab_microduck/robot/microduck")
USD = Path(os.environ.get("MICRODUCK_USD", "/workspace/isaaclab/logs/microduck/microduck.usd"))


def standing_pose():
    key = ElementTree.parse(MODEL / "scene_walk.xml").find("./keyframe/key[@name='STAND']")
    if key is None:
        raise ValueError("The upstream Microduck scene has no STAND keyframe")
    tree = ElementTree.parse(MODEL / "robot_walk.xml")
    names = [joint.attrib["name"] for joint in tree.findall("./worldbody//joint")]
    values = [float(item) for item in key.attrib["qpos"].split()]
    return tuple(values[:3]), dict(zip(names, values[7:], strict=True))


def asset_config(prim_path, *, fixed_base=False):
    position, joints = standing_pose()
    return ArticulationCfg(
        prim_path=prim_path,
        spawn=sim_utils.UsdFileCfg(
            usd_path=str(USD.with_name("microduck_fixed.usd") if fixed_base else USD),
        ),
        init_state=ArticulationCfg.InitialStateCfg(pos=position, joint_pos=joints),
        actuators={
            "joints": ImplicitActuatorCfg(
                joint_names_expr=list(joints),
                stiffness=18.0, damping=0.8, effort_limit_sim=0.8, velocity_limit_sim=8.0,
            ),
        },
    )


def spawn_microduck(cfg):
    """Select the imported trunk articulation separately from the MJCF world."""
    from isaaclab.assets import Articulation

    cfg.spawn.func(cfg.prim_path, cfg.spawn, translation=cfg.init_state.pos, orientation=cfg.init_state.rot)
    return Articulation(cfg.replace(prim_path=cfg.prim_path + "/trunk_base", spawn=None))
