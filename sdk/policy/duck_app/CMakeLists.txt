# duck-app-template 1  このひな形の版です。duck project migrate が更新に使うので、この行は消さないでください。
cmake_minimum_required(VERSION 3.22)
project(duck_app LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# duck project generate が生成します。
#   ROBOT_SIGNAL_LIBS      io.yaml で選んだ信号のメッセージパッケージ
#   ROBOT_ROS2_PACKAGES    そのうち、ROS 2 でビルドするときにだけ探すパッケージ
#   ROBOT_MODEL_SOURCES    学習済みモデルの C のコード（推論アプリは model.c、それ以外は空）
include(signals.cmake)

# 実行ファイルの名前。duck コマンドが SIM 用（simapp_NAME）と機体用（app_NAME）を指定します。
if(NOT DEFINED DUCK_NAME)
  set(DUCK_NAME duck_app)
endif()

# ソースを増やすときは、この行の最後に書き足します。
add_executable(${DUCK_NAME} main.cpp ${ROBOT_MODEL_SOURCES})

# ソースは rclcpp の API だけを使うので、同じコードを 2 通りにビルドできます。
find_package(RobotSDK CONFIG QUIET)
if(RobotSDK_FOUND)
  # SIM（x86_64）と機体（aarch64、Yocto SDK）。rclcpp 互換の LWRCL をリンクします。
  # ソースが #include するメッセージパッケージも自動でリンクします。止めるには set(ROBOT_MESSAGE_SCAN OFF)
  # を書き、使うパッケージを下の行に並べます。
  target_link_libraries(${DUCK_NAME} PRIVATE RobotSDK::rclcpp ${ROBOT_SIGNAL_LIBS})
else()
  # ROS 2（colcon build または cmake）。本物の rclcpp をリンクします。
  find_package(rclcpp REQUIRED)
  target_link_libraries(${DUCK_NAME} PRIVATE rclcpp::rclcpp)
  foreach(package ${ROBOT_SIGNAL_LIBS} ${ROBOT_ROS2_PACKAGES})
    find_package(${package} REQUIRED)
    target_link_libraries(${DUCK_NAME} PRIVATE ${${package}_TARGETS})
  endforeach()
endif()
install(TARGETS ${DUCK_NAME} RUNTIME DESTINATION .)

# PC でビルドしたときは、学習時の PyTorch の出力とモデルの計算が一致することを確かめます（ctest）。
if(NOT CMAKE_CROSSCOMPILING)
  enable_testing()
  add_test(NAME self_test COMMAND ${DUCK_NAME} --self-test)
endif()
