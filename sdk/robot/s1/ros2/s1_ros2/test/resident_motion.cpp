// A resident app of the S1 (s1 project start NAME): publishes the wheel rates 1, 1, 1, 1 on NS/sdk/cmd_wheels every
// 40 ms until it is terminated. test_contract.py gives it the marked Zenoh id of the Launcher.
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/float64_multi_array.hpp>
#include <chrono>
#include <thread>

int main(int argc,char** argv) {
    if(argc!=2) return 2;
    rclcpp::init(0,nullptr);
    auto node=std::make_shared<rclcpp::Node>("resident_motion");
    auto pub=node->create_publisher<std_msgs::msg::Float64MultiArray>(std::string(argv[1])+"/sdk/cmd_wheels",1);
    std_msgs::msg::Float64MultiArray rates;
    rates.data={1.,1.,1.,1.};
    while(rclcpp::ok()) {
        pub->publish(rates);
        rclcpp::spin_some(node);
        std::this_thread::sleep_for(std::chrono::milliseconds(40));
    }
    rclcpp::shutdown();
}
