// SIM only. Decode camera/image_color/ffmpeg into BGR pixels on camera/image_decoded.
#include <chrono>
#include <image_transport/image_transport.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/image.hpp>

int main(int argc, char **argv) {
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("s1_video_decoder");
  using Image = sensor_msgs::msg::Image;
  // Keep the raw publisher alive until the ffmpeg plugin finishes draining frames.
  auto output = node->create_publisher<Image>("camera/image_decoded", 2);
  image_transport::Subscriber input;
  bool active = false;
  // Without a consumer there is no input subscription, so the SIM also stops encoding for it.
  auto demand = node->create_wall_timer(std::chrono::milliseconds(200), [&] {
    const bool wanted = output->get_subscription_count() > 0;
    if (wanted == active) return;
    active = wanted;
    if (!wanted) {
      input.shutdown();
      return;
    }
    // image_transport appends the transport name: camera/image_color/ffmpeg.
    input = image_transport::create_subscription(
        node.get(), "camera/image_color",
        [output](const Image::ConstSharedPtr &image) {
          if (rclcpp::ok()) output->publish(*image);
        }, "ffmpeg");
  });
  rclcpp::spin(node);
  input.shutdown();
  rclcpp::shutdown();
  return 0;
}
