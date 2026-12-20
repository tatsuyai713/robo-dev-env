"""Shared MJCF forward kinematics and ROS visualisation messages."""
import numpy as np
from geometry_msgs.msg import Point, Pose, Quaternion, Transform, TransformStamped, Vector3
from std_msgs.msg import ColorRGBA, Header
from visualization_msgs.msg import Marker, MarkerArray


def quaternion(q):
    return Quaternion(x=float(q[1]), y=float(q[2]), z=float(q[3]), w=float(q[0]))


def link_transforms(robot, stamp):
    import mujoco
    result = []
    for i in range(1, robot.model.nbody):
        parent = robot.model.body_parentid[i]
        rotation = robot.data.xmat[parent].reshape(3, 3).T
        x, y, z = rotation @ (robot.data.xpos[i] - robot.data.xpos[parent])
        q = np.empty(4)
        mujoco.mju_mat2Quat(q, (rotation @ robot.data.xmat[i].reshape(3, 3)).ravel())
        result.append(TransformStamped(
            header=Header(stamp=stamp, frame_id=robot.model.body(parent).name),
            child_frame_id=robot.model.body(i).name,
            transform=Transform(translation=Vector3(x=float(x), y=float(y), z=float(z)), rotation=quaternion(q))))
    return result


def visual_meshes(robot, stamp, source):
    """RViz loads the same STL files as the web URDF layer."""
    import mujoco
    markers = []
    directory = source / "src/mjlab_microduck/robot/microduck/assets"
    for geom in np.flatnonzero(robot.model.geom_group == 2):
        mesh = robot.model.geom_dataid[geom]
        model = robot.model
        offset = np.empty(3)
        inv = np.empty(4)
        pos = np.empty(3)
        quat = np.empty(4)
        mujoco.mju_negPose(offset, inv, model.mesh_pos[mesh], model.mesh_quat[mesh])
        mujoco.mju_mulPose(pos, quat, model.geom_pos[geom], model.geom_quat[geom], offset, inv)
        rgba = model.mat_rgba[model.geom_matid[geom]]
        markers.append(Marker(
            header=Header(stamp=stamp, frame_id=model.body(model.geom_bodyid[geom]).name),
            ns="microduck", id=int(geom), type=Marker.MESH_RESOURCE, frame_locked=True,
            mesh_resource=(directory / (model.mesh(mesh).name + ".stl")).resolve().as_uri(),
            pose=Pose(position=Point(x=float(pos[0]), y=float(pos[1]), z=float(pos[2])), orientation=quaternion(quat)),
            scale=Vector3(x=1., y=1., z=1.),
            color=ColorRGBA(r=float(rgba[0]), g=float(rgba[1]), b=float(rgba[2]), a=float(rgba[3]))))
    return MarkerArray(markers=markers)



def isaac_transforms(links, stamp):
    return [TransformStamped(
        header=Header(stamp=stamp, frame_id="world"), child_frame_id=name,
        transform=Transform(translation=Vector3(x=x, y=y, z=z), rotation=quaternion(q)))
        for name, (x, y, z), q in links]


def asset_markers(directory, stamp):
    """Read static STL offsets and colours without loading a physics engine."""
    import xml.etree.ElementTree as ET
    root = ET.parse(directory / "robot_groundcontact_backlash.xml")
    colors = {m.get("name"): list(map(float, m.get("rgba").split())) for m in root.findall(".//asset/material")}
    markers = []
    for body in root.findall(".//body"):
        for geom in body.findall("geom[@class='visual']"):
            x, y, z = map(float, geom.get("pos", "0 0 0").split())
            q = list(map(float, geom.get("quat", "1 0 0 0").split()))
            r, g, b, a = colors.get(geom.get("material"), (1., 1., 1., 1.))
            markers.append(Marker(
                header=Header(stamp=stamp, frame_id=body.get("name")),
                ns="microduck", id=len(markers), type=Marker.MESH_RESOURCE, frame_locked=True,
                mesh_resource=(directory / "assets" / (geom.get("mesh") + ".stl")).resolve().as_uri(),
                pose=Pose(position=Point(x=x, y=y, z=z), orientation=quaternion(q)),
                scale=Vector3(x=1., y=1., z=1.), color=ColorRGBA(r=r, g=g, b=b, a=a)))
    return MarkerArray(markers=markers)
