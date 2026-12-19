# io.yaml から自動生成。CMakeLists.txt が読み込みます。
# io.yaml で選んだ信号のメッセージパッケージ
set(ROBOT_SIGNAL_LIBS fixedsized_msgs geometry_msgs std_msgs visualization_msgs)
# ROS 2 でビルドするときにだけ探すパッケージ（LWRCL では SDK のヘッダーだけで足ります）
set(ROBOT_ROS2_PACKAGES )
# ソースが #include するメッセージパッケージ（<パッケージ/msg|srv|action/…>）も、ROS 2 でのビルドで探します
# （SDK の LWRCL のビルドでは sdk/cmake/MessagePackages.cmake が同じパッケージを自動でリンクします）
file(GLOB_RECURSE robot_sources_ LIST_DIRECTORIES false RELATIVE "${CMAKE_CURRENT_LIST_DIR}"
     "${CMAKE_CURRENT_LIST_DIR}/*.hpp" "${CMAKE_CURRENT_LIST_DIR}/*.h" "${CMAKE_CURRENT_LIST_DIR}/*.cpp" "${CMAKE_CURRENT_LIST_DIR}/*.cc")
foreach(robot_source_ IN LISTS robot_sources_)
  if(robot_source_ MATCHES "(^|/)(build|install|log|CMakeFiles|[.][^/]*)/")
    continue()
  endif()
  file(STRINGS "${CMAKE_CURRENT_LIST_DIR}/${robot_source_}" robot_lines_
       REGEX "^[ \t]*#[ \t]*include[ \t]*[<\"][A-Za-z0-9_]+/(msg|srv|action)/")
  foreach(robot_line_ IN LISTS robot_lines_)
    if(robot_line_ MATCHES "[<\"](([A-Za-z0-9_]+)/(msg|srv|action)/[^>\"]*)"
       AND NOT EXISTS "${CMAKE_CURRENT_LIST_DIR}/${CMAKE_MATCH_1}" AND NOT CMAKE_MATCH_2 IN_LIST ROBOT_SIGNAL_LIBS)
      list(APPEND ROBOT_ROS2_PACKAGES ${CMAKE_MATCH_2})
    endif()
  endforeach()
endforeach()
list(REMOVE_DUPLICATES ROBOT_ROS2_PACKAGES)
# 学習済みモデルの C のコード（推論アプリだけ）
set(ROBOT_MODEL_SOURCES model.c)
# io.yaml の runtime（同じグループの Native アプリと共有する IPC 領域）
set(ROBOT_IPC_GROUP duo01)
