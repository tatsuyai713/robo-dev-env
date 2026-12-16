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
  const original = VideoPlayer.prototype.decode;
  const streams = new WeakMap<VideoPlayer, Stream>();
  VideoPlayer.prototype.decode = function (data, timestamp, type) {
    const fallback = () => original.call(this, data, timestamp, type);
    if (!this.decoderConfig()?.codec.startsWith("avc1")) return fallback();
    let stream = streams.get(this);
    if (!stream) {
      stream = new Stream();
      streams.set(this, stream);
    }
    const current = stream;
    return new Promise<VideoFrame | undefined>((resolve, reject) => {
      current.submit(data, timestamp, { resolve, reject, fallback, key: type === "key", start: performance.now() });
    });
  };
}
