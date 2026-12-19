cmake_minimum_required(VERSION 3.16)
project(fixedsized_msgs)
find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
# The camera/image_yuy2 type of the robot's s1_camera, for rclcpp in the SIM. LWRCL generates it from
# dev-env/vendor/lwrcl/data_types/.../fixedsized_msgs/msg/*.idl; the fields here are the same, so the
# rmw_zenoh type name and RIHS01 hash match (s1_ros2/test/test_fixedsized_msgs.py checks the hash).
rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/FixedTime.msg" "msg/FixedString32.msg" "msg/FixedString64.msg" "msg/FixedHeader.msg"
  "msg/FixedImage360pYuy2.msg")
ament_export_dependencies(rosidl_default_runtime)
ament_package()
