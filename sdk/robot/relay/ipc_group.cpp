// io.yaml runtime.ipc_group. Linked into a Native S1 app by RobotSDKConfig.cmake.
// The apps of one group, each with or without a relay, meet in one Native domain outside
// their own folders. LWRCL creates it 0700 and rejects a directory of another user.
// s1_camera lends its colour frames to every group it finds there (onboard/preview.hpp).
#include <cstdlib>

__attribute__((constructor)) static void robot_ipc_group() {
    // Before main, so before LWRCL reads the variable. An explicit setting wins.
    if (!std::getenv("LWRCL_NATIVE_CONFIG"))
        setenv("LWRCL_IPC_DIR", "/tmp/s1-native-" ROBOT_IPC_GROUP, 0);
}
