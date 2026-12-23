// Every _wasm_bridge timer firing reaches its own callback, including the
// ones that fire while Python is inside an Asyncify sleep, whether or not
// anyone polls afterwards.
//
//   node variants/webassembly/tests/timers.mjs builds/webassembly/omnipython
import assert from "node:assert/strict";
import http from "node:http";
import path from "node:path";
import { mock } from "node:test";

const server = http.createServer((req, res) => {
    setTimeout(() => {
        res.writeHead(200, { "Content-Type": "text/plain" });
        res.end(`body:${req.url}`);
    }, req.url === "/slow" ? 60 : 0);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const { port } = server.address();
const baseUrl = `http://127.0.0.1:${port}`;

try {
const dir = path.resolve(process.argv[2]);
const { loadMicroPython } = await import(path.join(dir, "micropython.mjs"));
const mp = await loadMicroPython({ stdout: (l) => console.log(l), stderr: (l) => console.error(l) });

// Periodic timers and a one-shot that all fire during sleeps. The poll after
// each sleep keeps only an id of its own, as a single-timer client would.
await mp.runPythonAsync(`
import _wasm_bridge, time
counts = {1: 0, 2: 0, 3: 0}
def counter(i):
    def cb():
        counts[i] += 1
    return cb
_wasm_bridge.timer_start(1, 10, True, counter(1))
_wasm_bridge.timer_start(2, 25, True, counter(2))
_wasm_bridge.timer_start(3, 30, False, counter(3))
t0 = time.ticks_ms()
for _ in range(30):
    _wasm_bridge.sleep_ms(10)
    while _wasm_bridge.timer_poll() is not None:
        pass
ms = time.ticks_diff(time.ticks_ms(), t0)
_wasm_bridge.timer_cancel(1)
_wasm_bridge.timer_cancel(2)
print("over", ms, "ms of sleeps:", counts)
assert counts[1] >= ms // 10 // 2, "the 10 ms timer lost its firings"
assert counts[2] >= ms // 25 // 2, "the 25 ms timer lost its firings"
assert counts[3] == 1, "the one-shot was not delivered once"
`);

// One-shots that fire during a sleep that nobody polls after, in a script
// that then ends: each is delivered once, and a later timer still runs.
await mp.runPythonAsync(`
late = {4: 0, 5: 0, 6: 0}
def later(i):
    def cb():
        late[i] += 1
    return cb
_wasm_bridge.timer_start(4, 5, False, later(4))
_wasm_bridge.timer_start(5, 10, False, later(5))
_wasm_bridge.sleep_ms(60)
_wasm_bridge.timer_start(6, 20, False, later(6))
`);
await new Promise((resolve) => setTimeout(resolve, 200));
await mp.runPythonAsync(`
print("one-shots after the script ended:", late)
assert late == {4: 1, 5: 1, 6: 1}, "a firing during the sleep was not delivered"
`);

// A timer callback queued during _wasm_bridge.sleep_ms runs inside the async
// entry at call depth 1 and can suspend in _wasm_bridge.http_get.
await mp.runPythonAsync(`
fetched_bridge = []
def fetch_from_bridge_sleep():
    status, body, _ = _wasm_bridge.http_get("${baseUrl}/from-bridge-sleep")
    fetched_bridge.append((status, body))
_wasm_bridge.timer_start(10, 10, False, fetch_from_bridge_sleep)
_wasm_bridge.sleep_ms(60)
print("queued http_get under _wasm_bridge.sleep_ms:", fetched_bridge)
assert fetched_bridge == [(200, b"body:/from-bridge-sleep")], f"unexpected fetch result: {fetched_bridge}"
`);

// A timer that comes due inside one time.sleep_ms runs when that sleep ends,
// before the next statement, once, and not again after the script ends.
await mp.runPythonAsync(`
order = []
stamps = {}
t_start = time.ticks_ms()
def on_due():
    order.append("timer")
    stamps["timer"] = time.ticks_diff(time.ticks_ms(), t_start)
_wasm_bridge.timer_start(7, 25, False, on_due)
order.append("before_sleep")
time.sleep_ms(90)
stamps["after_sleep"] = time.ticks_diff(time.ticks_ms(), t_start)
order.append("after_sleep")
print("time.sleep_ms order:", order, "stamps:", stamps)
assert order == ["before_sleep", "timer", "after_sleep"], f"timer did not run before the next statement: {order}"
assert stamps["timer"] <= stamps["after_sleep"], f"timer timestamp after next statement: {stamps}"
`);
await new Promise((resolve) => setTimeout(resolve, 150));
await mp.runPythonAsync(`
assert order == ["before_sleep", "timer", "after_sleep"], f"timer ran again after the script ended: {order}"
`);

// A timer callback queued during time.sleep_ms can also suspend in http_get,
// and an exception raised by one queued callback does not stick the delivery
// guard for subsequent callbacks.
await mp.runPythonAsync(`
fetched_time = []
def raising_cb():
    raise ValueError("expected timer failure")
def fetch_from_time_sleep():
    status, body, _ = _wasm_bridge.http_get("${baseUrl}/from-time-sleep")
    fetched_time.append((status, body))
_wasm_bridge.timer_start(11, 10, False, raising_cb)
time.sleep_ms(40)
_wasm_bridge.timer_start(12, 10, False, fetch_from_time_sleep)
time.sleep_ms(60)
print("queued http_get under time.sleep_ms:", fetched_time)
assert fetched_time == [(200, b"body:/from-time-sleep")], f"unexpected fetch result: {fetched_time}"
`);

// A 10 ms periodic timer whose callback sleeps with time.sleep_ms(25) never
// overlaps itself, and the main program still finishes and cancels it.
await mp.runPythonAsync(`
active = 0
max_active = 0
periodic_runs = 0
def periodic_sleeper():
    global active, max_active, periodic_runs
    active += 1
    if active > max_active:
        max_active = active
    periodic_runs += 1
    time.sleep_ms(25)
    active -= 1

t0 = time.ticks_ms()
_wasm_bridge.timer_start(13, 10, True, periodic_sleeper)
for _ in range(10):
    time.sleep_ms(50)
_wasm_bridge.timer_cancel(13)
elapsed = time.ticks_diff(time.ticks_ms(), t0)
print("periodic 10ms with 25ms sleep:", {"runs": periodic_runs, "max_active": max_active, "active": active, "ms": elapsed})
assert 5 <= periodic_runs <= 10, f"one run for each sleep at most: {periodic_runs}"
assert max_active == 1 and active == 0, f"periodic sleeper overlapped itself: max_active={max_active}, active={active}"
assert elapsed < 2000, f"a slow periodic callback starved the program: {elapsed} ms"
`);

// The same for a callback that waits in the bridge's own sleep or a fetch, in a
// program and, after it has ended, in callbacks the page delivers.
for (const [how, wait] of [
    ["sleep_ms", "_wasm_bridge.sleep_ms(60)"],
    ["http_get", `_wasm_bridge.http_get("${baseUrl}/slow")`],
]) {
    await mp.runPythonAsync(`
depth = deepest = runs = others = 0
def slow_cb():
    global depth, deepest, runs
    depth += 1
    runs += 1
    deepest = max(deepest, depth)
    ${wait}
    depth -= 1
def other_cb():
    global others
    others += 1
t0 = time.ticks_ms()
_wasm_bridge.timer_start(18, 20, True, slow_cb)
_wasm_bridge.timer_start(19, 20, True, other_cb)
for _ in range(10):
    time.sleep_ms(30)
elapsed = time.ticks_diff(time.ticks_ms(), t0)
print("slow ${how} callback:", {"runs": runs, "deepest": deepest, "others": others, "ms": elapsed})
assert deepest == 1 and depth == 0, f"a callback ran inside itself, {deepest} deep"
assert 5 <= runs <= 10 and others >= 5, f"runs: {runs}, the other timer: {others}"
assert elapsed < 3000, f"a slow callback starved the program: {elapsed} ms"
runs = others = 0
`);
    await new Promise((resolve) => setTimeout(resolve, 600));
    await mp.runPythonAsync(`
_wasm_bridge.timer_cancel(18)
_wasm_bridge.timer_cancel(19)
print("  and after the program ended:", {"runs": runs, "deepest": deepest, "others": others})
assert deepest == 1, f"a callback ran inside itself, {deepest} deep"
assert runs >= 2 and others >= 2, f"a timer stopped after the program ended: {runs}, {others}"
`);
    await new Promise((resolve) => setTimeout(resolve, 150));
}

// One-shots that come due inside another callback as the script ends are left
// over from its last delivery. The page still calls each of them once.
await mp.runPythonAsync(`
left = []
def starts_two():
    _wasm_bridge.timer_start(16, 5, False, lambda: left.append(16))
    _wasm_bridge.timer_start(17, 5, False, lambda: left.append(17))
    time.sleep_ms(40)
    left.append("slept")
_wasm_bridge.timer_start(15, 5, False, starts_two)
time.sleep_ms(20)
`);
await new Promise((resolve) => setTimeout(resolve, 150));
await mp.runPythonAsync(`
print("left over at the end:", left)
assert left == ["slept", 16, 17], f"a left-over firing was lost or ran twice: {left}"
`);

// A timer that fires after the script has ended, as an app that lives on its
// timers does, can still fetch and sleep, and the page keeps running.
await mp.runPythonAsync(`
idle = []
def fetch_when_idle():
    status, body, _ = _wasm_bridge.http_get("${baseUrl}/idle")
    idle.append((status, body))
    _wasm_bridge.sleep_ms(200)
    idle.append("slept")
_wasm_bridge.timer_start(14, 10, False, fetch_when_idle)
`);
let longest = 0;
let last = performance.now();
const ticker = setInterval(() => {
    const now = performance.now();
    longest = Math.max(longest, now - last);
    last = now;
}, 5);
await new Promise((resolve) => setTimeout(resolve, 600));
clearInterval(ticker);
console.log("idle callback: longest page stall", Math.round(longest), "ms");
if (longest > 150) throw new Error(`an idle callback's sleep held the page for ${longest} ms`);
await mp.runPythonAsync(`
print("idle callback:", idle)
assert idle == [(200, b"body:/idle"), "slept"], f"an idle callback could not fetch and sleep: {idle}"
`);

// Shutdown must clear the new host timeout when an idle one-shot rearms its ID.
const nativeSetTimeout = globalThis.setTimeout;
const nativeClearTimeout = globalThis.clearTimeout;
let successor;
const rearmDelay = 30_000;
const setMock = mock.method(globalThis, "setTimeout", (callback, delay, ...args) => {
    const handle = nativeSetTimeout(callback, delay, ...args);
    if (delay === rearmDelay) successor = handle;
    return handle;
});
const clearMock = mock.method(globalThis, "clearTimeout");
try {
    let rearmed;
    const ready = new Promise((resolve) => { rearmed = resolve; });
    mp.registerJsModule("test_timer_host", { rearmed });
    mp.runPython(`
from test_timer_host import rearmed
_wasm_bridge.audio_state(False)

def rearm():
    _wasm_bridge.timer_start(20, ${rearmDelay}, False)
    rearmed()

_wasm_bridge.timer_start(20, 0, False, rearm)
`);
    await ready;
    assert.ok(successor, "the one-shot did not create its successor");
    mp._module.omnipythonBridge.shutdown();
    assert.ok(clearMock.mock.calls.some(({ arguments: args }) => args[0] === successor),
        "shutdown did not clear the rearmed one-shot's host timeout");
    console.log("shutdown cleared a self-rearmed one-shot");
} finally {
    setMock.mock.restore();
    clearMock.mock.restore();
    nativeClearTimeout(successor);
}
console.log("timers: ok");
} finally {
    server.close();
}
