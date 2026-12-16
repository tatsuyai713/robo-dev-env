// Keep the entire ordered HTTP exchange off the rendering thread.
export {};
const id = crypto.randomUUID();
let ready = false;
let pending = Promise.resolve();
let failed = false;

async function decode(data: Uint8Array, timestamp: number) {
  const response = await fetch(`http://127.0.0.1:19574/${id}`, {
    method: "POST",
    body: new Uint8Array(data),
    signal: AbortSignal.timeout(ready ? 2000 : 10000),
    credentials: "omit",
    referrerPolicy: "no-referrer",
  });
  if (!response.ok) throw new Error(`NVDEC HTTP ${response.status}`);
  const result = await response.arrayBuffer();
  const header = new DataView(result);
  const frame = new VideoFrame(new Uint8Array(result, 8), {
    format: "NV12", codedWidth: header.getUint32(0), codedHeight: header.getUint32(4), timestamp,
    transfer: [result],
  } as VideoFrameBufferInit & { transfer: ArrayBuffer[] }); // Missing from lib.dom.d.ts.
  try {
    self.postMessage({ frame }, { transfer: [frame] });
    ready = true;
  } finally {
    frame.close();
  }
}

self.onmessage = ({ data: { packet, timestamp } }) => {
  pending = pending.then(async () => {
    if (failed) return;
    try {
      await decode(packet, timestamp);
    } catch (err) {
      failed = true;
      self.postMessage({ error: String(err) });
    }
  });
};
