"""Display the SIL joint and clock topics in RViz."""
from pathlib import Path

from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    description = Path(__file__).with_name("pendulum.urdf").read_text()
    return LaunchDescription([
        Node(
            package="robot_state_publisher", executable="robot_state_publisher",
            parameters=[{"robot_description": description, "use_sim_time": True}],
            remappings=[("joint_states", "/sil/joint_states"), ("/clock", "/sil/clock")],
        ),
        Node(
            package="rviz2", executable="rviz2",
            parameters=[{"use_sim_time": True}], remappings=[("/clock", "/sil/clock")],
        ),
    ])
