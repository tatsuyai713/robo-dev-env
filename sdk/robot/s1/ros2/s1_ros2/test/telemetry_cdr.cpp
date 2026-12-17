#include "onboard/telemetry_cdr.hpp"
#include <cassert>

template<class T> void check(const T& m) {
    using S=lwrcl::Serialization<T>;
    std::vector<uint8_t> ref(S::serialized_size(m));
    S::serialize_into(m,reinterpret_cast<char*>(ref.data()),ref.size());
    assert(S::serialize_to_vector(m)==ref);
}
int main() {
    for(int n=0;n<24;n++) {
        sensor_msgs::msg::Imu i{};
        i.header.frame_id=std::string(n,'a');
        i.header.stamp.sec=-2;
        i.header.stamp.nanosec=12345;
        i.orientation.x=1.25;
        i.orientation.w=-0.125;
        i.orientation_covariance[8]=2;
        i.angular_velocity.y=3;
        i.angular_velocity_covariance[4]=4;
        i.linear_acceleration.z=5;
        i.linear_acceleration_covariance[0]=6;
        check(i);
        nav_msgs::msg::Odometry o{};
        o.header=i.header;
        o.child_frame_id=std::string(n/2,'b');
        o.pose.pose.position.z=7;
        o.pose.pose.orientation=i.orientation;
        o.pose.covariance[35]=8;
        o.twist.twist.linear=i.linear_acceleration;
        o.twist.twist.angular=i.angular_velocity;
        o.twist.covariance[0]=-9;
        check(o);
        tf2_msgs::msg::TFMessage tf{};
        check(tf);
        tf.transforms.resize(2);
        tf.transforms[0].header=i.header;
        tf.transforms[0].child_frame_id=o.child_frame_id;
        tf.transforms[0].transform.translation=i.angular_velocity;
        tf.transforms[1].transform.rotation=i.orientation;
        check(tf);
        sensor_msgs::msg::JointState j{};
        j.header=i.header;
        check(j);
        j.name={i.header.frame_id,o.child_frame_id,"joint"};
        j.position={1,2,3};
        j.velocity={4,5,6};
        check(j);
        j.effort={7,8,9};
        check(j);
    }
}
