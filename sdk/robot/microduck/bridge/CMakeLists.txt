cmake_minimum_required(VERSION 3.22)
project(duck_bridge LANGUAGES CXX)
# One source for SIM (--target sil) and the robot (--target yocto --backend zenoh).
# The robot's stock Debian runs the Yocto build with its runtime libraries
# bundled by sdk/tools/duck_bridge.py, see docs/MD/User/Microduck/06.
find_package(RobotSDK CONFIG REQUIRED)
if(NOT TARGET RobotSDK::rclcpp)
  message(FATAL_ERROR "duck_bridge publishes ROS topics: build with --target sil or --target yocto --backend zenoh")
endif()
set(DUCK_BRIDGE_MESSAGES sensor_msgs geometry_msgs nav_msgs tf2_msgs diagnostic_msgs rosgraph_msgs std_msgs)

add_executable(duck_bridge bridge.cpp)
target_compile_options(duck_bridge PRIVATE -Wall -Wextra)
target_link_libraries(duck_bridge PRIVATE RobotSDK::microduck RobotSDK::rclcpp ${DUCK_BRIDGE_MESSAGES} pthread)
install(TARGETS duck_bridge RUNTIME DESTINATION .)

if(NOT CMAKE_CROSSCOMPILING)
  enable_testing()
  add_executable(test_duck_bridge tests/test_bridge.cpp)
  target_compile_options(test_duck_bridge PRIVATE -Wall -Wextra)
  target_link_libraries(test_duck_bridge PRIVATE RobotSDK::microduck RobotSDK::rclcpp ${DUCK_BRIDGE_MESSAGES})
  add_test(NAME duck_bridge COMMAND test_duck_bridge ${CMAKE_CURRENT_SOURCE_DIR}/tests/data)
endif()
