#pragma once
// Who sent a motion command (cmd_vel, local/follow_rates, sdk/cmd_wheels, cmd_gimbal) to the hardware node.
//
// The S1 Launcher (sdk/tools/robot_units.py start(), and the shared SIM through the same function) gives every
// resident app, one started with s1 project start NAME and not in a session, a Zenoh session id whose four
// lowest bytes are resident_marker. LWRCL's publisher gid is that session id with only bytes 12-15 changed
// (the entity id), so the marker reaches the subscriber in MessageInfo's publisher_gid. The hardware node
// ignores motion from such a publisher: a resident app never moves the robot, also not while another session
// (s1 bench, s1 project start OTHER --supervised) holds the bench lease. Apps of a session (S1_ONESHOT=1:
// s1 project run, start --supervised) get an ordinary random id; they run only as long as their session.
// This is the Zenoh counterpart of the Native relay's rule "follow requires a temporary session".
// Not authentication: an app that sets its own Zenoh id on purpose is not stopped by it.
#include <cstdint>
#include <cstring>

namespace s1 {
inline constexpr uint8_t resident_marker[4]={0x53,0x31,0x52,0x41};  // "S1RA"; robot_units.RESIDENT_MARKER

inline bool resident_publisher(const uint8_t* gid) {
    return std::memcmp(gid,resident_marker,sizeof resident_marker)==0;
}

// info: rclcpp::MessageInfo (LWRCL's or ROS 2's).
template<class Info> bool resident_publisher(const Info& info) {
    const auto& rmw=info.get_rmw_message_info();
    return resident_publisher(rmw.publisher_gid.data);
}
}
