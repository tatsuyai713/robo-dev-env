"""Shared MJCF forward kinematics and ROS visualisation messages."""
import mujoco
import numpy as np
from geometry_msgs.msg import Point, Pose, Quaternion, Transform, TransformStamped, Vector3
from std_msgs.msg import ColorRGBA, Header
from visualization_msgs.msg import Marker, MarkerArray


def quaternion(q):
    return Quaternion(x=float(q[1]), y=float(q[2]), z=float(q[3]), w=float(q[0]))


def link_transforms(robot, stamp):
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


