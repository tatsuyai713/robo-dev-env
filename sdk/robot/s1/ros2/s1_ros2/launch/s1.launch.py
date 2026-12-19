import atexit
from pathlib import Path
import os
import shutil
import tempfile

from s1_ros2.model import description as expand_model
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

DEFAULTS = dict(external_sim_driver='false', mesh_materials='true', router=os.environ.get('S1_ROS_ROUTER', 'true'), sim='true', rviz='false', namespace='',
                world=os.environ.get('S1_SIM_WORLD', '').strip() or 'arena')  # arena | ball (s1_ros2/scene.py)


def private_tempdir():
    """launch_ros writes each parameter dict to /tmp/launch_params_* and never deletes it (two per S1 SIM start).
    Put them in a folder of this launch that goes away when it exits."""
    folder = tempfile.mkdtemp(prefix='s1-launch-')
    tempfile.tempdir = folder
    atexit.register(shutil.rmtree, folder, True)


def nodes(context):
    private_tempdir()
    share = Path(get_package_share_directory('s1_ros2'))
    description = Path(get_package_share_directory('robomaster_description'))
    model = description / 'urdf' / 'robomaster_s1.urdf.xacro'
    args = {key: LaunchConfiguration(key).perform(context) for key in DEFAULTS}
    xml = expand_model(model, args.pop('mesh_materials').lower() in ('true', '1'))
    external = args.pop('external_sim_driver').lower() in ('true', '1')
    namespace = args.pop('namespace')
    simulation = args['sim'].lower() in ('true', '1')
    if not simulation:
        raise ValueError('The ROS 2 driver is SIM-only')
    namespace = '/'+(namespace.strip('/') or 'sim')
    tf = [('/tf', 'tf'), ('/tf_static', 'tf_static')]
    rviz = args.pop('rviz')
    router = args.pop('router')
    prefix = namespace[1:]+'/'  # All frames start with the namespace, as on the robot.
    params = {k: ParameterValue(LaunchConfiguration(k), value_type=bool if k == 'sim' else str)
              for k, v in args.items()}
    params['model_xml'] = ParameterValue(xml, value_type=str)
    result = [
        Node(package='robot_state_publisher', executable='robot_state_publisher',
             namespace=namespace, remappings=tf, parameters=[dict(robot_description=ParameterValue(xml, value_type=str),
                                                  frame_prefix=prefix)]),
        Node(package='s1_ros2', executable='s1_video_decoder', namespace=namespace, output='screen',
             parameters=[{'camera.image_color.ffmpeg.decoders.h264': 'h264'}]),
        Node(package='s1_ros2', executable='robomaster_driver', namespace=namespace, remappings=tf,
             parameters=[params], output='screen')]
    if external:
        if args['sim'].lower() not in ('true', '1'):
            raise ValueError('external driver is for SIL only')
        result.pop()  # Policy SIL owns the physics clock and publishes the sensor topics.
    if router.lower() in ('true', '1'):
        port = int(os.environ.get('S1_ROS_PORT', '7448'))
        result.insert(0, Node(package='rmw_zenoh_cpp', executable='rmw_zenohd',
            additional_env={'ZENOH_CONFIG_OVERRIDE': f'listen/endpoints=["tcp/127.0.0.1:{port}"]'}))
    if rviz.lower() in ('true', '1'):
        config = (share/'rviz/s1.rviz').read_text()
        config = config.replace('Frame: sim/', 'Frame: '+prefix).replace('TF Prefix: sim', 'TF Prefix: '+prefix[:-1])
        path = Path(tempfile.mkdtemp(prefix='s1-rviz-'))/'s1.rviz'
        path.write_text(config)
        result.append(Node(package='rviz2', executable='rviz2', namespace=namespace, remappings=tf,
                           arguments=['-d', str(path)]))
    return result


def generate_launch_description():
    return LaunchDescription([DeclareLaunchArgument(k, default_value=v) for k,v in DEFAULTS.items()]
                             + [OpaqueFunction(function=nodes)])
