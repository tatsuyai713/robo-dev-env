// Only intercept Lichtblick H.264 in the KDE browser.
import { VideoPlayer } from "@lichtblick/den/video";

type Job = {
  resolve: (frame: VideoFrame | undefined) => void;
  reject: (error: unknown) => void;
  fallback: () => Promise<VideoFrame | undefined>;
  key: boolean;
  start: number;
};

class Stream {
  worker?: Worker;
  queue: Job[] = [];
  failed = false;
  waitKey = true;
  idle?: ReturnType<typeof setTimeout>;
  count = 0;

  fallback(job: Job) {
    if (this.waitKey && !job.key) return job.resolve(undefined);
    this.waitKey = false;
    job.fallback().then(job.resolve, job.reject);
  }

  stop() {
    this.worker?.terminate();
    this.worker = undefined;
    this.waitKey = true;
  }

  fail(error: string) {
    console.warn("NVDEC unavailable, switching to WebCodecs", error);
    this.failed = true;
    this.stop();
    for (const job of this.queue.splice(0)) this.fallback(job);
  }

  submit(packet: Uint8Array, timestamp: number, job: Job) {
    if (this.failed) return this.fallback(job);
    if (!this.worker && !job.key) return job.resolve(undefined);
    clearTimeout(this.idle);
    this.queue.push(job);
    try {
      if (!this.worker) {
        const worker = new Worker(new URL("./nvdec.worker.ts", import.meta.url));
        this.worker = worker;
        worker.onerror = (err) => this.fail(err.message);
        worker.onmessageerror = () => this.fail("Invalid decoder response");
        worker.onmessage = ({ data: { frame, error } }) => {
          if (!frame) return this.fail(error);
          const next = this.queue.shift();
          if (!next) return frame.close();
          this.count++;
          if (next.key) console.debug("Lichtblick NVDEC", frame.codedWidth, frame.codedHeight,
            "frames", this.count, "queue", this.queue.length, "ms", Math.round(performance.now() - next.start));
          next.resolve(frame);
          if (!this.queue.length) this.idle = setTimeout(() => this.stop(), 25000);
        };
      }
      // Keep the original packet available for WebCodecs if NVDEC fails.
      this.worker.postMessage({ packet, timestamp });
    } catch (err) {
      this.fail(String(err));
    }
  }
}

if (location.hostname === "gateway" && !new URLSearchParams(location.search).has("noNvdec")) {
  // decode() delegates to decodeFrames(), which also replays a whole GOP after a seek.
  const original = VideoPlayer.prototype.decodeFrames;
  const streams = new WeakMap<VideoPlayer, Stream>();
  VideoPlayer.prototype.decodeFrames = async function (frames) {
    if (!frames.length || !this.decoderConfig()?.codec.startsWith("avc1")) {
      return await original.call(this, frames);
    }
    let stream = streams.get(this);
    if (!stream) {
      stream = new Stream();
      streams.set(this, stream);
    }
    const current = stream;
    const fallback = async (chunk: (typeof frames)[number]) => {
      const result = await original.call(this, [chunk]);
      return "frame" in result ? result.frame : undefined;
    };
    // Submit synchronously so concurrent calls keep their order.
    const decoded = await Promise.allSettled(frames.map(async (chunk) =>
      await new Promise<VideoFrame | undefined>((resolve, reject) => {
        current.submit(chunk.data, chunk.timestampMicros, { resolve, reject, fallback: async () => await fallback(chunk), key: chunk.type === "key", start: performance.now() });
      })));
    const target = decoded.pop();
    for (const reference of decoded) {
      if (reference.status === "fulfilled") reference.value?.close();
    }
    if (target?.status === "rejected") throw target.reason;
    return target?.value ? { type: "target", frame: target.value } : { type: "timeout" };
  };
}
