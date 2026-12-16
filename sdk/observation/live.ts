import "./nvdec";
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
  // Read the actual topic list inside PlayerManager so the same URL works
  // for live hardware and simulation without relying on a launch flag.
  const { RobotLayout } = await import("./RobotLayout");
  const { WebRoot } = await import("../../../packages/suite-web/src/WebRoot");
  const { StudioApp } = await import("@lichtblick/suite-base");
  const Shell = ({ children }: { children: React.JSX.Element }) =>
    createElement(RobotLayout, {
      s1: robot === "s1", robotd: new URLSearchParams(location.search).get("source") === "robotd",
      children,
    });
  return { rootElement: createElement(WebRoot, {
    extraProviders: undefined, dataSources: undefined, children: createElement<{ Shell: typeof Shell }>(StudioApp, { Shell }),
  }) };
});
