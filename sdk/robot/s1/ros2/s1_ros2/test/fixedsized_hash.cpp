// Prints the rmw_zenoh type name and RIHS01 hash that LWRCL Zenoh keys camera/image_yuy2 with.
// lwrcl_contract.sh compares them with the SIM's rosidl package ros2/fixedsized_msgs.
#include <rclcpp/rclcpp.hpp>
#include <fixedsized_msgs/msg/fixed_image360p_yuy2.hpp>
#include <iostream>
int main() {
    using Image=fixedsized_msgs::msg::FixedImage360pYuy2;
    std::cout<<lwrcl::zenoh_compat::get_dds_type_name<Image>()<<' '<<lwrcl::zenoh_compat::get_type_hash<Image>()<<std::endl;
}
