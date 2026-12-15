// Keep the raw publisher alive until the ffmpeg plugin finishes draining frames.
#include <image_transport/image_transport.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/image.hpp>

int main(int argc, char **argv) {
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("s1_video_decoder");
  using Image = sensor_msgs::msg::Image;
  auto output = node->create_publisher<Image>("camera/image_color", 2);
  auto input = image_transport::create_subscription(
      node.get(), "camera/image_color",
      [output](const Image::ConstSharedPtr &image) {
        if (rclcpp::ok()) output->publish(*image);
      }, "ffmpeg");
  rclcpp::spin(node);
  input.shutdown();
  rclcpp::shutdown();
  return 0;
}
