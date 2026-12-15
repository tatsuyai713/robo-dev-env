The complete `urdf/` and `meshes/` directories are unmodified copies from
[jeguzzi/robomaster_ros](https://github.com/jeguzzi/robomaster_ros/tree/a8cdf42b5a7157fa3699eaa9dbb6ae021570c9c3/robomaster_description).
See the original repository's MIT license in LICENSE.

This package only installs the upstream description assets and attribution.
The SDK launch file in `s1_ros2` expands `urdf/robomaster_s1.urdf.xacro`
with its original defaults. The ROS namespace and TF frame prefix are set
by the launch file, keeping the model's joint names unchanged.

The build also generates an RViz-specific copy in rviz_meshes. The conversion
ignores exported vertex color masks, maps linear diffuse colors to sRGB and
sets ambient fill. Positions, normals, topology, texture coordinates and PNG
images are preserved. The launch file binds TOP_Base_Color.png explicitly and
selects the DAE submesh materials on other links. Use mesh_materials:=false
to compare the unmodified Xacro expansion.
