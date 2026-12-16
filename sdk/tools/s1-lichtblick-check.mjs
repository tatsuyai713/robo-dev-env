// Require actual CDR traffic, not just ROS graph discovery.
await new Promise((resolve) => setTimeout(resolve, 1500));
const ws = new WebSocket(`ws://127.0.0.1:${process.argv[2]}/`, ["foxglove.websocket.v1", "foxglove.sdk.v1"]);
const wanted = new Set(["/tf", "/tf_static", "/imu", "/camera/image_color",
  "/camera/image_color/ffmpeg", "/diagnostics", "/sdk/wheel_speeds",
  "/joint_states", "/audio", "/sdk/raw", "/sdk/system", "/sdk/services", "/sdk/inputs"].map(topic => "/sim" + topic));
// The same type as the robot, so one Image panel decodes both.
const video = "foxglove_msgs/msg/CompressedVideo";
const ids = new Map();
const timer = setTimeout(() => {
  console.error("Missing S1 topics:", [...wanted]);
  process.exit(1);
}, 18000);
ws.onerror = (event) => { if (wanted.size) throw event.error; };
ws.binaryType = "arraybuffer";
ws.onmessage = ({ data }) => {
  if (typeof data === "string") {
    const msg = JSON.parse(data);
    if (msg.op === "serverInfo" && msg.capabilities.includes("clientPublish")) {
      throw new Error("Expected read-only bridge");
    }
    if (msg.op !== "advertise") return;
    const subscriptions = [];
    for (const ch of msg.channels) {
      if (wanted.has(ch.topic) && !ids.has(ch.id) && ch.encoding === "cdr") {
        if (ch.topic === "/sim/camera/image_color" && ch.schemaName !== video) {
          throw new Error(`Expected ${video}, got ${ch.schemaName}`);
        }
        ids.set(ch.id, ch.topic);
        subscriptions.push({ id: ch.id, channelId: ch.id });
      }
    }
    if (subscriptions.length) ws.send(JSON.stringify({ op: "subscribe", subscriptions }));
    return;
  }
  const packet = new DataView(data);
  if (packet.byteLength < 18 || packet.getUint8(0) !== 1) return;
  const topic = ids.get(packet.getUint32(1, true));
  if (!wanted.delete(topic)) return;
  console.log("CDR", topic, packet.byteLength - 13);
  if (!wanted.size) {
    clearTimeout(timer);
    ws.close();
  }
};
