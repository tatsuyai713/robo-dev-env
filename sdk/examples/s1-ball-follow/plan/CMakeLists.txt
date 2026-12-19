# s1-app-template 3  このひな形の版です。s1 project migrate が更新に使うので、この行は消さないでください。
cmake_minimum_required(VERSION 3.22)
project(s1_app LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# s1 project generate が生成します。
#   ROBOT_SIGNAL_LIBS      io.yaml で選んだ信号のメッセージパッケージ
#   ROBOT_ROS2_PACKAGES    そのうち、ROS 2 でビルドするときにだけ探すパッケージ（robomaster_msgs）
#   ROBOT_MODEL_SOURCES    学習済みモデルの C のコード（推論アプリは model.c、それ以外は空）
include(signals.cmake)

# ソースを増やすときは、この行の最後に書き足します。
add_executable(s1_app main.cpp ${ROBOT_MODEL_SOURCES})

# ソースは rclcpp の API だけを使うので、同じコードを 2 通りにビルドできます。
find_package(RobotSDK CONFIG QUIET)
if(RobotSDK_FOUND)
  # S1 実機と SIM（s1 project build）。rclcpp 互換の LWRCL をリンクします。
  target_link_libraries(s1_app PRIVATE RobotSDK::rclcpp ${ROBOT_SIGNAL_LIBS})
else()
  # ROS 2（colcon build または cmake）。本物の rclcpp をリンクします。
  find_package(rclcpp REQUIRED)
  target_link_libraries(s1_app PRIVATE rclcpp::rclcpp)
  foreach(package ${ROBOT_SIGNAL_LIBS} ${ROBOT_ROS2_PACKAGES})
    find_package(${package} REQUIRED)
    target_link_libraries(s1_app PRIVATE ${${package}_TARGETS})
  endforeach()
endif()

if(ANDROID)
  install(TARGETS s1_app RUNTIME DESTINATION bin)
else()
  install(TARGETS s1_app RUNTIME DESTINATION .)
endif()
