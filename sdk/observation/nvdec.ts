// Only intercept Lichtblick's H.264 player inside the KDE browser.
// Keep WebCodecs intact for other codecs, external browsers and fallback.
import { VideoPlayer } from "@lichtblick/den/video";

async function decodeNvidia(id: string, data: Uint8Array, timestamp: number, cold: boolean): Promise<VideoFrame> {
  const response = await fetch(`http://127.0.0.1:19574/${id}`, {
    method: "POST",
    body: new Uint8Array(data),
    // CUDA context creation can exceed two seconds on the first request.
    signal: AbortSignal.timeout(cold ? 10000 : 2000),
    credentials: "omit",
    referrerPolicy: "no-referrer",
  });
  if (!response.ok) throw new Error(`NVDEC HTTP ${response.status}`);
  const result = await response.arrayBuffer();
  const header = new DataView(result);
  return new VideoFrame(new Uint8Array(result, 8), {
    format: "NV12", codedWidth: header.getUint32(0), codedHeight: header.getUint32(4), timestamp,
  });
}

if (location.hostname === "gateway" && !new URLSearchParams(location.search).has("noNvdec")) {
  const original = VideoPlayer.prototype.decode;
  const streams = new WeakMap<VideoPlayer, { id: string; pending: Promise<void>; ready: boolean; failed: boolean; waitKey: boolean }>();
  VideoPlayer.prototype.decode = async function (data, timestamp, type) {
    if (!this.decoderConfig()?.codec.startsWith("avc1")) {
      return await original.call(this, data, timestamp, type);
    }
    let stream = streams.get(this);
    if (!stream) {
      if (type !== "key") return undefined;
      stream = { id: crypto.randomUUID(), pending: Promise.resolve(), ready: false, failed: false, waitKey: false };
      streams.set(this, stream);
    }
    const state = stream;
    const task = state.pending.then(async () => {
      if (!state.failed) {
        try {
          const frame = await decodeNvidia(state.id, data, timestamp, !state.ready);
          if (!state.ready) console.info("Lichtblick NVDEC active", frame.codedWidth, frame.codedHeight);
          state.ready = true;
          if (type === "key") console.debug("Lichtblick NVDEC", frame.codedWidth, frame.codedHeight);
          return frame;
        } catch (err) {
          state.failed = true;
          console.warn("NVDEC unavailable, switching to WebCodecs", String(err));
          state.waitKey = true;
        }
      }
      if (state.waitKey && type !== "key") return undefined;
      state.waitKey = false;
      return await original.call(this, data, timestamp, type);
    });
    state.pending = task.then(() => {}, () => {});
    return await task;
  };
}
