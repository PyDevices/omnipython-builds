// The page's sound goes to the speaker and comes from the microphone chosen
// through Module.omnipythonBridge.route, before audio is on and while it runs,
// and a speaker the browser refuses is reported once by routeError. The
// microphone is asked for as it is, without the browser's echo cancelling,
// noise suppression or level riding.
//
// Two gestures that start it at once (a click is a pointerdown and a
// pointerup) open one microphone through one recorder, an AudioWorklet where
// the browser has them, and what the worklet posts is what a read returns.
//
//   node variants/webassembly/tests/audio_route.mjs builds/webassembly/omnipython
import path from "node:path";

const dir = path.resolve(process.argv[2]);
const sinks = [];
const opened = [];
let processors = 0;
let worklets = [];
globalThis.AudioWorkletNode = class {
  constructor(context, name) { this.name = name; this.port = {}; worklets.push(this); }
  connect() {}
  disconnect() {}
};
globalThis.Blob ||= class { constructor(parts) { this.parts = parts; } };
URL.createObjectURL = () => "blob:recorder";
URL.revokeObjectURL = () => {};
class FakeContext {
  constructor() {
    this.state = "suspended"; this.sinkId = ""; this.destination = {}; this.sampleRate = 48000;
    this.audioWorklet = { addModule: async (url) => { if (url !== "blob:recorder") throw new Error(url); } };
  }
  async resume() { this.state = "running"; }
  async setSinkId(id) {
    if (id === "gone") throw new Error("NotFoundError");
    sinks.push(id); this.sinkId = id;
  }
  createMediaStreamSource(stream) { return { stream, connect() {}, disconnect() {} }; }
  createScriptProcessor() { processors++; return { connect() {}, disconnect() {} }; }
}
globalThis.AudioContext = FakeContext;
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  value: { mediaDevices: { getUserMedia: async (c) => { opened.push(JSON.stringify(c.audio)); return { getTracks: () => [{ stop() {} }] }; } } },
});

const { loadMicroPython } = await import(path.join(dir, "micropython.mjs"));
const mp = await loadMicroPython({ stdout: (l) => console.log(l), stderr: (l) => console.error(l) });
// Asking whether audio is on exports the host's controls, as a page's first
// output does.
mp.runPython("import _wasm_bridge\n_wasm_bridge.audio_state(False)");
const bridge = globalThis.Module.omnipythonBridge;
const fail = (what) => { console.error("FAIL", what); process.exitCode = 1; };

// A program that opens the microphone before the page has it is given it at
// the next gesture: until then the microphone is on its way, and reads nothing.
mp.runPython(`
assert _wasm_bridge.audio_state(True) == 1, "the microphone wasn't asked for"
assert _wasm_bridge.audio_readinto(bytearray(64), 16000, 1, 16, True, False) == 0, "an early read wasn't empty"
`);
if (opened.length) fail("the microphone opened before a gesture: " + opened.join(" "));

if (!bridge || !bridge.route) fail("the bridge has no route()");
else {
  await bridge.route("out", "hp");            // chosen before audio is on
  await bridge.enableAudio(false);
  if (sinks.join() !== "hp") fail("audio started on " + sinks.join());
  await bridge.route("out", "");              // back to the default while playing
  if (sinks.join() !== "hp,") fail("the default came back as " + sinks.join());
  await bridge.route("out", "gone");
  const error = bridge.routeError("out");
  if (!error || !error.includes("speaker")) fail("a refused speaker said " + error);
  if (bridge.routeError("out") !== null) fail("the error came back twice");
  await bridge.route("in", "mic");            // before the microphone is on: kept
  await Promise.all([bridge.enableAudio(true), bridge.enableAudio(true)]);
  await bridge.enableAudio(true);             // already recording: nothing new
  if (processors !== 0 || worklets.length !== 1) fail(worklets.length + " worklets and " + processors + " processors record the microphone");
  else {
    worklets[0].port.onmessage({ data: [new Float32Array(1024).fill(0.5)] });
    mp.runPython(`
buf = bytearray(4096)
n = _wasm_bridge.audio_readinto(buf, 48000, 1, 16, True, False)
assert n == 2048, "read %d bytes of the posted block" % n
assert abs((buf[0] | buf[1] << 8) - 16384) <= 1, "the posted block read as %r" % buf[:2]
`);
  }
  await bridge.route("in", "");               // while recording: a new stream
  const raw = '"echoCancellation":false,"noiseSuppression":false,"autoGainControl":false';
  if (opened.join(" ") !== '{"deviceId":{"exact":"mic"},' + raw + '} {' + raw + '}') fail("microphones opened " + opened.join(" "));
}
console.log(process.exitCode ? "audio_route: failed" : "audio_route: ok");
