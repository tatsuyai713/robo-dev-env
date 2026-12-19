cmake_minimum_required(VERSION 3.22)
project(s1_telemetry LANGUAGES CXX)
find_package(RobotSDK CONFIG REQUIRED)
add_executable(s1_telemetry main.cpp)
target_link_libraries(s1_telemetry PRIVATE RobotSDK::rclcpp std_msgs sensor_msgs geometry_msgs nav_msgs tf2_msgs dl)
target_include_directories(s1_telemetry PRIVATE /sdk/robot/s1)
target_compile_features(s1_telemetry PRIVATE cxx_std_17)
install(TARGETS s1_telemetry RUNTIME DESTINATION bin)
if(ROBOT_TARGET STREQUAL "s1-zenoh")
  # LWRCL type support: fast CDR encoders for the telemetry messages (Serialization<T> specializations).
  # Selected here, for the LWRCL build only, so main.cpp stays plain rclcpp (the PC SIM builds it
  # against real rclcpp, which serializes as usual).
  target_compile_options(s1_telemetry PRIVATE "SHELL:-include ${CMAKE_CURRENT_SOURCE_DIR}/telemetry_cdr.hpp")
  # s1_camera lends colour frames to Native IPC groups (preview.hpp), as the relay does.
  include(/sdk/cmake/S1Ashmem.cmake)
  s1_ashmem(s1_telemetry PRIVATE)
  file(COPY "/opt/android/zenoh/${ANDROID_ABI}/native/include/transport"
       DESTINATION "${CMAKE_CURRENT_BINARY_DIR}/ipc")
  target_include_directories(s1_telemetry BEFORE PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/ipc")
  target_include_directories(s1_telemetry PRIVATE /sdk/robot)
  target_sources(s1_telemetry PRIVATE /sdk/robot/fixedsized_msgs/msg/FixedImage360pYuy2.cpp)
  target_link_libraries(s1_telemetry PRIVATE fixedsized_msgs)
  target_compile_definitions(s1_telemetry PRIVATE S1_NATIVE_CAMERA=1)
  include(/sdk/cmake/TelemetryAuth.cmake)
  telemetry_auth(s1_telemetry)
endif()
