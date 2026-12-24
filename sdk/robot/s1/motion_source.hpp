#pragma once
// Who sent a motion command (cmd_vel, local/follow_rates, sdk/cmd_wheels, cmd_gimbal) to the hardware node.
//
// The S1 Launcher (sdk/tools/robot_units.py start(), and the shared SIM through the same function) gives every
// resident app, one started with s1 project start NAME, a Zenoh session id whose four lowest bytes are
// resident_marker. LWRCL's publisher gid is that session id with only bytes 12-15 changed (the entity id), so
// the marker reaches the subscriber in MessageInfo's publisher_gid. The hardware node takes motion from
//  - a resident app while the Launcher sends RESIDENT: no session is open and no software stop is latched;
//  - any other publisher only while a paired session (s1 bench, s1 teleop) holds the bench lease (BENCH).
// During a session the resident apps' motion is ignored, so the operator's commands are not mixed with theirs.
// Not authentication: a peer that sets such a Zenoh id on purpose passes for a resident app.
#include <cstdint>
#include <cstring>
#include <string>

namespace s1 {
// Whose motion the hardware node takes now, from the Launcher's line. An unknown line permits nothing.
enum class Motion { None, Resident, Session };
inline Motion motion_permission(const std::string& line) {
    return line=="BENCH" ? Motion::Session : line=="RESIDENT" ? Motion::Resident : Motion::None;
}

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
