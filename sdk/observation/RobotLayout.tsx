import { useMessagePipeline } from "@lichtblick/suite-base/components/MessagePipeline";
import { s1Layout, s1DeviceLayout } from "./S1Layout";
import { useEffect, useRef, type PropsWithChildren } from "react";
import { useCurrentLayoutActions, useCurrentLayoutSelector } from "@lichtblick/suite-base/context/CurrentLayoutContext";
import { useLayoutManager } from "@lichtblick/suite-base/context/LayoutManagerContext";


const urdf = "f82838c0-8c40-4ce5-9443-4273bf06802e";
const plot = {
  xAxisVal: "timestamp", showLegend: true, isSynced: true, legendDisplay: "floating",
  showXAxisLabels: true, showYAxisLabels: true, showPlotValuesInLegend: true,
  ...(new URLSearchParams(location.search).get("robot") === "microduck" ? { followingViewWidth: 10 } : {}),
};
const imu = (field: string, unit: string) => ({
  paths: ["x", "y", "z"].map((axis) => ({
    value: `/microduck/imu.${field}.${axis}`, label: `${axis.toUpperCase()} (${unit})`,
    enabled: true, timestampMethod: "receiveTime",
  })),
  ...plot,
});
const grid = "76e26367-0da2-4626-8df8-12ac3468098a";
const data = {
  layout: {
    direction: "row" as const, splitPercentage: 56,
    first: {
      direction: "column" as const, first: "3D!microduck", second: "Plot!joints", splitPercentage: 70,
    },
    second: {
      direction: "column" as const, first: "Plot!gyro", splitPercentage: 34,
      second: { direction: "column" as const, first: "Plot!accel", second: "Tab!duckStatus", splitPercentage: 52 },
    },
  },
  configById: {
    "Plot!gyro": imu("angular_velocity", "rad/s"),
    "Plot!accel": imu("linear_acceleration", "m/s²"),
    "3D!microduck": {
      followTf: "trunk_base", followMode: "follow-position",
      scene: { meshUpAxis: "z_up", transforms: { showLabel: false, axisScale: 0.01 } },
      transforms: Object.fromEntries(
        ("world trunk_base yaw2roll hip_l upper_leg_left leg_left ankle_left cable_guide " +
         "neck_pitch yaw_bearing_surface bottom_head_shell jaw yaw2roll_2 hip_l_2 upper_leg_right " +
         "leg_right ankle_right microduck_imu").split(" ").map((id) => [`frame:${id}`, { visible: false }]),
      ),
      cameraState: {
        distance: 0.65, perspective: true, phi: 70, thetaOffset: 55, fovy: 45,
        near: 0.005, far: 100, target: [0, 0, 0], targetOffset: [0, 0, 0.02],
        targetOrientation: [0, 0, 0, 1],
      },

      layers: {
        [urdf]: {
          instanceId: urdf, layerId: "foxglove.Urdf", visible: true, label: "Microduck",
          sourceType: "url", url: new URL("/models/microduck.urdf", location.origin).href,
        },
        [grid]: {
          instanceId: grid, layerId: "foxglove.Grid", visible: true, frameLocked: true,
          label: "Ground", frameId: "world", size: 2, divisions: 20, lineWidth: 1, color: "#7894ba",
          position: [0, 0, 0], rotation: [0, 0, 0], order: 1,
        },
      },
    },
    "Plot!joints": {
      paths: [2, 3, 4].map((index) => ({
        value: `/microduck/joint_states.position[${index}]`,
        enabled: true, timestampMethod: "receiveTime",
      })),
      ...plot,
    },
    "Tab!duckStatus": {
      activeTabIdx: 0,
      tabs: [
        { title: "Diagnostics", layout: "DiagnosticSummary!duck" },
        { title: "Pose", layout: "RawMessages!pose" },
        { title: "Details", layout: "RawMessages!duckDiagnostics" },
      ],
    },
    "DiagnosticSummary!duck": { topicToRender: "/diagnostics", sortByLevel: true, minLevel: 0, pinnedIds: [], hardwareIdFilter: "" },
    "RawMessages!duckDiagnostics": { topicPath: "/diagnostics", expansion: "all" },
    "RawMessages!pose": { topicPath: "/microduck/base_pose", expansion: "all" },
  },
  globalVariables: {}, playbackConfig: { speed: 1 }, userNodes: {},
};

// Both plot expressions and the 3D panel's topic keys contain ROS paths.
// framed: coordinate frames start with the namespace too, as on every real S1.
function scopedLayout<T>(layout: T, prefix: string, framed: boolean): T {
  const scope = (v: string) => v.startsWith("/") && !v.startsWith(prefix + "/") ? prefix + v : v;
  return JSON.parse(JSON.stringify(layout, (key, value: unknown) => {
    if (key === "topics" && value && typeof value === "object") {
      return Object.fromEntries(Object.entries(value).map(([topic, config]) => [scope(topic), config]));
    }
    if (typeof value !== "string") return value;
    if (framed && key === "framePrefix") return prefix.slice(1) + "/";
    if (framed && (key === "followTf" || key === "frameId")) {
      return prefix.slice(1) + "/" + value;
    }
    return scope(value);
  })!) as T;
}

// Wait for Lichtblick to restore the user's layout before selecting the robot layout.
export function RobotLayout({ children, robotd = false, s1 = false, playback = false }: PropsWithChildren<{robotd?: boolean; s1?: boolean; playback?: boolean}>) {
  // Select the same panels for live and recorded fixed-size ROS messages.
  // Preserve the existing robot dashboards when regular telemetry is present.
  const fixed = useMessagePipeline(({ playerState }) => {
    const topics = playerState.activeData?.topics ?? [];
    if (topics.some(t => /\/(sdk\/raw|microduck\/imu|camera\/image_color)$/.test(t.name))) return "";
    return topics.filter(t => /^fixedsized_msgs\/(msg\/)?/.test(t.schemaName ?? ""))
      .map(t => [t.name, t.schemaName].join("\t")).sort().join("\n");
  });
  const prefix = useMessagePipeline(({ playerState }) => {
    const pattern = s1 ? /^\/(sim|s1_\w+)\/(odom|sdk\/raw|imu|rl\/goal)$/ : /^\/(sim|duck_\w+)\/microduck\//;
    const topic = playerState.activeData?.topics.find(({ name }) => pattern.test(name));
    return topic ? "/" + topic.name.split("/")[1] : "";
  });
  // SIM recordings made before its frames were prefixed have none of these topics.
  const currentSim = useMessagePipeline(({ playerState }) => playerState.activeData?.topics.some(
    ({ name }) => /^\/sim\/(sim\/state|audio|sdk\/(system|services))$/.test(name)) ?? false);
  const framed = s1 && (prefix.startsWith("/s1_") || (prefix === "/sim" && (!playback || currentSim)));
  const name = fixed ? "FixedSize • " + fixed.split("\n").map(t => t.split("\t")[0]).join(", ") : (prefix === "/sim" ? (framed ? "SIM • 3D + Camera • " : "SIM • ") : prefix ? prefix.slice(1) + (s1 ? " • 3D + Camera • " : " • ") : "") + "Diagnostics • " + (s1 ? (playback ? "RoboMaster S1 • MCAP" : "RoboMaster S1 • Live")
    : robotd ? "Microduck • robotd + duck_bridge" : "Microduck • Kinematics and IMU");
  const manager = useLayoutManager();
  const { setSelectedLayoutId } = useCurrentLayoutActions();
  const ready = useCurrentLayoutSelector((s) => s.selectedLayout?.data != undefined);
  const started = useRef("");
  useEffect(() => {
    if (!ready || started.current === name) return;
    started.current = name;
    void (async () => {
      // robot.state has orientation and gyro, but no accelerometer samples.
      // duck_bridge adds the safety state (status) and robotd odometry.
      const entries = fixed.split("\n").map(t => t.split("\t"));
      const image = entries.find(([, type]) => type?.includes("/FixedImage"))?.[0];
      const cloud = entries.find(([, type]) => type?.endsWith("PointCloud"))?.[0];
      const extra = entries.find(([, type]) => type && !type.includes("/FixedImage") && !type.endsWith("PointCloud"))?.[0];
      const panels = [image && "Image!fixed", cloud && "3D!fixed", extra && "RawMessages!fixed"].filter(Boolean) as string[];
      const fixedLayout = {
        layout: panels.length === 3
          ? { direction: "row" as const, first: panels[0]!, second: {direction:"column" as const, first:panels[1]!,second:panels[2]!} }
          : panels.length === 2 ? {direction:"row" as const,first:panels[0]!,second:panels[1]!} : panels[0] ?? "RawMessages!fixed",
        configById: {
          "Image!fixed": { imageMode: { imageTopic: image } },
          "3D!fixed": { topics: cloud ? { [cloud]: {visible:true} } : {} },
          "RawMessages!fixed": { topicPath: extra, expansion: "none" },
        },
        globalVariables: {}, playbackConfig: {speed:1}, userNodes: {},
      };
      const layoutData = fixed ? fixedLayout : s1 ? (prefix.startsWith("/s1_") ? s1DeviceLayout : s1Layout) : robotd ? { ...data, configById: {
        ...data.configById, "Plot!accel": imu("orientation", "quat"),
        "Tab!duckStatus": { activeTabIdx: 0, tabs: [
          { title: "Status", layout: "RawMessages!bridgeStatus" },
          ...data.configById["Tab!duckStatus"].tabs,
          { title: "Odometry", layout: "RawMessages!odom" },
        ] },
        "RawMessages!bridgeStatus": { topicPath: "/microduck/status.data", expansion: "all" },
        "RawMessages!odom": { topicPath: "/microduck/odom", expansion: "all" },
      } } : data;
      const layouts = await manager.getLayouts();
      const layout = layouts.find((item) => item.name === name) ??
        await manager.saveNewLayout({ name, data: prefix && !fixed ? scopedLayout(layoutData, prefix, framed) : layoutData, permission: "CREATOR_WRITE" });
      if (started.current === name) setSelectedLayoutId(layout.id);
    })();
  }, [ready, manager, setSelectedLayoutId, name, robotd, s1, prefix, framed, fixed]);
  return <>{children}</>;
}
