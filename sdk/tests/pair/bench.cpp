// Stand-in for the robot around the ball example's two nodes on LWRCL Native: the camera
// (s1_camera lends 640x360 YUY2 frames into the group's shared memory), the joint states,
// and a checker of the plan node's commands on local/follow_rates and leds/color.
// The nodes run stand-in models (vision_model.c, plan_model.c) with the example's own code around them.
//   0.0-0.8 s  a bright square where a floor ball would be: the plan node drives, LED on
//   0.8-1.2 s  the square high in the image (a wall, a shelf): the floor check refuses it, nothing moves, LED off
//   1.2-1.6 s  no frames: after the detection is 200 ms old (io.yaml model.timeout_ms) the plan node sends
//              nothing, and it never sends a command twice for the same detection
//   1.6-2.4 s  the floor square again: it drives again
#include <rclcpp/rclcpp.hpp>
#include <fixedsized_msgs/msg/fixed_image360p_yuy2.hpp>
#include <geometry_msgs/msg/twist_stamped.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <std_msgs/msg/color_rgba.hpp>
#include <algorithm>
#include <chrono>
#include <cstdio>

static int64_t wall_ns() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
}

int main(int argc, char** argv) {
    rclcpp::init(argc, argv);
    auto node = std::make_shared<rclcpp::Node>("bench", "/sim");
    using Image = fixedsized_msgs::msg::FixedImage360pYuy2;
    using Joints = sensor_msgs::msg::JointState;
    using Rates = geometry_msgs::msg::TwistStamped;
    using Color = std_msgs::msg::ColorRGBA;
    auto camera = node->create_publisher<Image>("camera/image_yuy2", 1);
    auto joints = node->create_publisher<Joints>("joint_states", 1);
    constexpr int64_t wall_start = 800000000, gap_start = 1200000000, gap_end = 1600000000;
    const int64_t begin = wall_ns();
    int frames = 0, floor_moving = 0, wall_cmds = 0, wall_moving = 0, gap_cmds = 0, again = 0;
    int lit_floor = 0, lit_wall = 0, stale = 0, repeated = 0;
    int64_t last_stamp = 0;
    auto rates = node->create_subscription<Rates>("local/follow_rates", 10, [&](Rates::SharedPtr msg) {
        const int64_t now = wall_ns(), t = now - begin;
        const int64_t stamp = int64_t(msg->header.stamp.sec) * 1000000000 + msg->header.stamp.nanosec;
        if (now - stamp > 80000000) ++stale;  // the robot would refuse it (s1/follow_rates.hpp)
        if (stamp <= last_stamp) ++repeated;
        last_stamp = stamp;
        const bool moves = msg->twist.linear.x || msg->twist.angular.x || msg->twist.angular.y || msg->twist.angular.z;
        if (t < wall_start - 100000000) floor_moving += moves;
        else if (t >= wall_start + 100000000 && t < gap_start) { ++wall_cmds; wall_moving += moves; }
        else if (t >= gap_start + 250000000 && t < gap_end) ++gap_cmds;
        else if (t >= gap_end + 100000000) again += moves;
    });
    auto led = node->create_subscription<Color>("leds/color", 10, [&](Color::SharedPtr msg) {
        const int64_t t = wall_ns() - begin;
        if (t < wall_start - 100000000) lit_floor += msg->r > .5f;
        else if (t >= wall_start + 100000000 && t < gap_start) lit_wall += msg->r > 0;
    });
    Joints state;
    state.position.assign(6, 0.);
    state.position[5] = .3;  // gimbal 17 deg down, as when it looks at a ball on the floor about 0.7 m ahead
    auto stamp = [](auto& header, int64_t t) {
        header.stamp.sec = t / 1000000000;
        header.stamp.nanosec = t % 1000000000;
    };
    int index = 0;
    auto camera_timer = node->create_wall_timer(std::chrono::microseconds(33333), [&] {
        const int64_t t = wall_ns() - begin;
        if (t >= gap_start && t < gap_end) return;
        auto loan = camera->borrow_loaned_message();
        auto& frame = loan.get();
        frame.width = 640;
        frame.height = 360;
        frame.step = 1280;
        frame.is_bigendian = false;
        constexpr char encoding[] = "yuv422_yuy2";
        frame.encoding.size = sizeof encoding - 1;
        std::copy(encoding, encoding + sizeof encoding - 1, frame.encoding.data.begin());
        frame.header.frame_id.size = 0;
        std::fill(frame.data.begin(), frame.data.end(), 128);
        // A 60x60 square, moving sideways: on the floor at rows 150-210, on the wall at rows 0-60 (above the
        // horizon at this tilt, so no floor ball can be there).
        const bool wall = t >= wall_start && t < gap_start;
        const int cx = 200 + (index++ * 7) % 240, top = wall ? 0 : 150;
        for (int y = top; y < top + 60; ++y)
            for (int x = cx - 30; x < cx + 30; ++x) frame.data[y * 1280 + 2 * x] = 230;
        stamp(frame.header, wall_ns());
        ++frames;
        camera->publish(std::move(loan));
    });
    auto joint_timer = node->create_wall_timer(std::chrono::milliseconds(20), [&] {
        stamp(state.header, wall_ns());
        joints->publish(state);
    });
    auto stop = node->create_wall_timer(std::chrono::milliseconds(2400), [] { rclcpp::shutdown(); });
    rclcpp::spin(node);
    std::printf("frames=%d; floor: moving=%d led=%d; wall: commands=%d moving=%d led=%d; no frames: commands=%d; "
                "floor again: moving=%d; stale stamps=%d repeated stamps=%d\n",
                frames, floor_moving, lit_floor, wall_cmds, wall_moving, lit_wall, gap_cmds, again, stale, repeated);
    return frames >= 55 && floor_moving >= 10 && lit_floor >= 10 && wall_cmds >= 5 && wall_moving == 0 &&
                   lit_wall == 0 && gap_cmds == 0 && again >= 10 && stale == 0 && repeated == 0
               ? 0
               : 1;
}
