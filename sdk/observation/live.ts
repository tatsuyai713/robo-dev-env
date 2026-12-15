import CommonRosTypes from "@lichtblick/rosmsg-msgs-common";
import { createElement } from "react";
import { main } from "../../../packages/suite-web/src/index";

const robot = new URLSearchParams(location.search).get("robot");
// The pinned viewer preloads Humble messages for every ROS 2 distro.
// Use the actual Jazzy declarations advertised by the S1 bridge instead.
if (robot === "s1") {
  for (const name of ["sensor_msgs/BatteryState", "visualization_msgs/Marker"]) {
    Reflect.deleteProperty(CommonRosTypes.ros2humble, name);
    Reflect.deleteProperty(CommonRosTypes.ros2humble, name.replace("/", "/msg/"));
  }
}
void main(async () => {
  if (robot !== "microduck" && robot !== "s1") return {};
  const { RobotLayout } = await import("./RobotLayout");
  return { extraProviders: [createElement(RobotLayout, {
    key: robot, s1: robot === "s1", robotd: new URLSearchParams(location.search).get("source") === "robotd",
  })] };
});
