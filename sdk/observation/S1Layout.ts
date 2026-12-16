const plot = (series: [string,string][]) => ({
  xAxisVal: "timestamp", showLegend: true, legendDisplay: "floating", isSynced: true,
  showXAxisLabels: true, showYAxisLabels: true, showPlotValuesInLegend: true,
  ...(new URLSearchParams(location.search).get("robot") === "s1" ? { followingViewWidth: 15 } : {}),
  paths: series.map(([value,label]) => ({value,label,enabled:true,timestampMethod:"receiveTime"})),
});
// Matched to the frame names in the upstream S1 xacro. An HTTP model URL also
// works in MCAP Navigator, where there is no ROS package lookup service.
const model = "ec9d23e2-7096-4bfd-9bc0-498a29eea966";
const grid = "32d676a6-49d4-4943-b38b-98dd1a1c0b13";
const scene = {
  topics: { "/camera/camera_info": { visible: true, distance: 0.35 }, "/markers": { visible: true }, "/sim/markers": { visible: true } },
  followTf: "base_link", followMode: "follow-position",
  scene: { meshUpAxis: "z_up", transforms: { showLabel: false, axisScale: 0.01 } },
  cameraState: {
    distance: 0.92, perspective: true, phi: 68, thetaOffset: 55, fovy: 45,
    near: 0.005, far: 100, target: [0, 0, 0], targetOffset: [0, 0, 0.14],
    targetOrientation: [0, 0, 0, 1],
  },
  layers: {
    [model]: {
      instanceId: model, layerId: "foxglove.Urdf", visible: true, label: "RoboMaster S1",
      framePrefix: "", sourceType: "url", url: new URL("/models/s1/s1.urdf", location.origin).href,
    },
    [grid]: {
      instanceId: grid, layerId: "foxglove.Grid", visible: true, frameLocked: true,
      frameId: "odom", label: "Ground • 0.1 m", size: 4, divisions: 40, color: "#566880",
      lineWidth: 1, position: [0, 0, 0], rotation: [0, 0, 0], order: 1,
    },
  },
};
const imu = (field: string, unit: string) => plot(["x", "y", "z"].map((axis): [string,string] =>
  [`/imu.${field}.${axis}`, `${axis} (${unit})`]));
// SIM and the robot publish JointState in FL, FR, RL, RR order.
const wheels = plot(["FL", "FR", "RL", "RR"].map(
  (id, i): [string,string] => [`/sdk/wheels.velocity[${i}]`, `${id} (rad/s)`],
));
// The robot and SIM append the two gimbal joints to the wheels (URDF signs: left and down).
const gimbal = plot([
  ["/joint_states.position[4]", "Yaw (rad)"], ["/joint_states.position[5]", "Pitch (rad)"],
  ["/joint_states.velocity[4]", "Yaw (rad/s)"], ["/joint_states.velocity[5]", "Pitch (rad/s)"],
]);
const command = plot([
  ["/rl/cmd_vel.linear.x", "vx (m/s)"], ["/rl/cmd_vel.linear.y", "vy (m/s)"],
  ["/rl/cmd_vel.angular.z", "yaw (rad/s)"],
]);
const goal = plot([
  ["/rl/goal.x", "Target X (m)"], ["/rl/goal.y", "Target Y (m)"],
  ["/odom.pose.pose.position.x", "X (m)"], ["/odom.pose.pose.position.y", "Y (m)"],
  ["/rl/distance.data", "Distance (m)"],
]);

export const s1Layout = {
  layout: {
    direction: "row" as const, splitPercentage: 54,
    first: {
      direction: "column" as const, first: "3D!s1", splitPercentage: 67,
      second: "Tab!s1plots",
    },
    second: {
      direction: "column" as const, first: "Image!s1", splitPercentage: 43,
      second: {
        direction: "column" as const, splitPercentage: 48, first: "DiagnosticSummary!s1",
        second: { direction: "row" as const, splitPercentage: 50, first: "Plot!s1gyro", second: "Plot!s1accel" },
      },
    },
  },
  configById: {
    "3D!s1": scene,
    "Tab!s1plots": {
      activeTabIdx: 0,
      tabs: [
        { title: "Wheels", layout: "Plot!s1wheels" },
        { title: "Gimbal", layout: "Plot!s1gimbal" },
        { title: "Goal", layout: "Plot!s1goal" },
        { title: "Velocity", layout: "Plot!s1command" },
        { title: "Vision", layout: "Plot!s1vision" },
        { title: "Latency", layout: "Plot!s1latency" },
        { title: "Diagnostics", layout: "RawMessages!s1diagnostics" },
        { title: "App", layout: "Plot!s1value" },
      ],
    },
    "Plot!s1value": plot([["/s1/value.data", "Application value"]]),
    "Image!s1": { imageMode: { imageTopic: "/camera/image_color" } },
    "RawMessages!s1diagnostics": { topicPath: "/diagnostics", expansion: "all" },
    "DiagnosticSummary!s1": { topicToRender: "/diagnostics", sortByLevel: true, minLevel: 0, pinnedIds: [], hardwareIdFilter: "" },
    "Plot!s1wheels": wheels, "Plot!s1gimbal": gimbal, "Plot!s1gyro": imu("angular_velocity", "rad/s"),
    "Plot!s1accel": imu("linear_acceleration", "m/s²"),
    "Plot!s1vision": plot([
      ["/vision/bright_region.point.x", "X (0–1)"], ["/vision/bright_region.point.y", "Y (0–1)"],
      ["/vision/confidence.data", "Confidence"],
    ]),
    "Plot!s1latency": plot([["/vision/inference_us.data", "NEON inference (µs)"]]),
    "Plot!s1goal": goal, "Plot!s1command": command,
  },
  globalVariables: {}, playbackConfig: { speed: 1 }, userNodes: {},
};

export const s1DeviceLayout = {
  ...s1Layout,
  layout: {
    ...s1Layout.layout,
    second: {
      ...s1Layout.layout.second,
      second: { ...s1Layout.layout.second.second, first: {
        direction: "row" as const, first: "RawMessages!s1battery", second: "RawMessages!s1ack",
      } },
    },
  },
  configById: {
    ...s1Layout.configById,
    "RawMessages!s1battery": { topicPath: "/battery", expansion: "all" },
    "RawMessages!s1ack": { topicPath: "/sdk/ack", expansion: "all" },
    "Plot!s1command": plot([["/cmd_vel.linear.x","vx (m/s)"],["/cmd_vel.angular.z","yaw (rad/s)"]]),
  },
};
