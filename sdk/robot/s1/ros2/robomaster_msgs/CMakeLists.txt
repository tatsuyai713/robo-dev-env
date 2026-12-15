cmake_minimum_required(VERSION 3.16)
project(robomaster_msgs)
find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(std_msgs REQUIRED)
rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/ChassisStatus.msg" "msg/AudioData.msg" "msg/ArmorHit.msg"
  "msg/H264Packet.msg" "msg/SpeakerCommand.msg" "msg/WheelSpeeds.msg"
  "msg/LEDEffect.msg" "msg/GimbalCommand.msg" "msg/BlasterLED.msg"
  DEPENDENCIES std_msgs)
ament_export_dependencies(rosidl_default_runtime)
install(FILES LICENSE NOTICE.md DESTINATION share/${PROJECT_NAME})
ament_package()
