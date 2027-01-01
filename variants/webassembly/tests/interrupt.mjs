// Ctrl-C interruption, event-loop responsiveness and queued timer delivery on
// the browser WebAssembly runtime, driven through replInit and
// replProcessCharWithAsyncify in raw REPL mode as Workbench drives it.
//
//   node variants/webassembly/tests/interrupt.mjs builds/webassembly/omnipython
import http from "node:http";
import path from "node:path";

const dir = path.resolve(process.argv[2]);
const { loadMicroPython } = await import(path.join(dir, "micropython.mjs"));

const decoder = new TextDecoder();
let rawOut = "";
const mp = await loadMicroPython({
    stdout: (bytes) => {
        rawOut += typeof bytes === "string" ? bytes : decoder.decode(bytes, { stream: true });
    },
    stderr: (bytes) => {
        rawOut += typeof bytes === "string" ? bytes : decoder.decode(bytes, { stream: true });
    },
    linebuffer: false,
});

const encoder = new TextEncoder();
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function check(label, ok, detail = "") {
    if (!ok) {
        console.error(`FAIL ${label}${detail ? "\n" + detail : ""}\n--- recent REPL output:\n${rawOut.slice(-600)}`);
        process.exit(1);
    }
    console.log(`ok   ${label}`);
}

function parseRawResponse(chunk) {
    // Raw REPL frames each execution as: OK<stdout>\x04<stderr>\x04>
    const okAt = chunk.indexOf("OK");
    if (okAt < 0) {
        return null;
    }
    const body = chunk.slice(okAt + 2);
    const firstEof = body.indexOf("\x04");
    if (firstEof < 0) {
        return null;
    }
    const secondEof = body.indexOf("\x04", firstEof + 1);
    if (secondEof < 0) {
        return null;
    }
    return {
        stdout: body.slice(0, firstEof),
        stderr: body.slice(firstEof + 1, secondEof),
        tail: body.slice(secondEof + 1),
    };
}

function startRaw(source) {
    const from = rawOut.length;
    for (const byte of encoder.encode(source)) {
        mp.replProcessCharWithAsyncify(byte);
    }
    const done = mp.replProcessCharWithAsyncify(0x04);
    return {
        done,
        chunk: () => rawOut.slice(from),
    };
}

async function execRaw(source) {
    const run = startRaw(source);
    await run.done;
    const parsed = parseRawResponse(run.chunk());
    check("raw REPL framed response", parsed !== null && parsed.tail.endsWith(">"), run.chunk());
    return parsed;
}

mp.replInit();
await mp.replProcessCharWithAsyncify(0x01); // Ctrl-A: enter raw REPL
check("entered raw REPL", rawOut.includes("raw REPL; CTRL-B to exit") && rawOut.endsWith(">"));

{
    const res = await execRaw("help()\n");
    check("help() shows how to start with OmniPython", res.stderr === "" &&
        res.stdout.includes("from board_config import display_drv") &&
        res.stdout.includes('omip.install("name")') && res.stdout.includes("Ctrl-C"));
}

// 1. Ctrl-C ends a loop on time.sleep_ms, and try/finally sees the interrupt.
{
    let ticks = 0;
    const iv = setInterval(() => { ticks++; }, 15);
    const run = startRaw(`
import time
cleaned = False
steps = 0
print("sleep_loop_started")
try:
    while True:
        steps += 1
        time.sleep_ms(20)
finally:
    cleaned = True
    print("finally_sleep_ms", steps)
`);
    while (!run.chunk().includes("sleep_loop_started")) {
        await wait(5);
    }
    const startTicks = ticks;
    await wait(140);
    const beforeTicks = ticks - startTicks;
    const t0 = performance.now();
    await mp.replProcessCharWithAsyncify(0x03);
    await run.done;
    const elapsed = performance.now() - t0;
    clearInterval(iv);
    const res = parseRawResponse(run.chunk());
    check("event loop setInterval ticks during time.sleep_ms", beforeTicks >= 2, `ticks=${beforeTicks}`);
    check("Ctrl-C ends a time.sleep_ms loop promptly", res !== null && res.stderr.includes("KeyboardInterrupt") && elapsed < 250, `elapsed=${elapsed.toFixed(1)}ms`);
    check("try/finally runs on Ctrl-C out of time.sleep_ms", res.stdout.includes("finally_sleep_ms") && res.tail.endsWith(">"));
}

// Prompt works right after the interrupt and runs a second program.
{
    const res = await execRaw(`print("after_1", cleaned, steps > 0)\n`);
    check("prompt runs a second program after time.sleep_ms interrupt", res.stdout.trim() === "after_1 True True" && res.stderr === "");
}

// 2. Ctrl-C ends a loop on _wasm_bridge.sleep_ms, and except KeyboardInterrupt catches it.
{
    const run = startRaw(`
import _wasm_bridge
caught = False
try:
    while True:
        _wasm_bridge.sleep_ms(20)
except KeyboardInterrupt:
    caught = True
    print("caught_bridge_sleep")
`);
    await wait(70);
    const t0 = performance.now();
    await mp.replProcessCharWithAsyncify(0x03);
    await run.done;
    const elapsed = performance.now() - t0;
    const res = parseRawResponse(run.chunk());
    check("Ctrl-C wakes _wasm_bridge.sleep_ms and except KeyboardInterrupt catches it",
        res !== null && res.stdout.trim() === "caught_bridge_sleep" && res.stderr === "" && elapsed < 250,
        `elapsed=${elapsed.toFixed(1)}ms stderr=${res?.stderr}`);
}

// 3. Ctrl-C ends time.sleep(30) within about 200 ms.
{
    let interruptElapsed = Infinity;
    const run = startRaw(`import time\ntime.sleep(30)\n`);
    await wait(50);
    const t0 = performance.now();
    await mp.replProcessCharWithAsyncify(0x03);
    await run.done;
    interruptElapsed = performance.now() - t0;
    const res = parseRawResponse(run.chunk());
    check("Ctrl-C ends time.sleep(30) within ~200 ms",
        res !== null && res.stderr.includes("KeyboardInterrupt") && interruptElapsed < 200,
        `interruptElapsed=${interruptElapsed.toFixed(1)}ms`);
}

// 4. Ctrl-C ends `while True: pass` (no sleep), setInterval keeps ticking during a tight loop,
//    and except KeyboardInterrupt / finally both work on a tight loop.
{
    let ticks = 0;
    const iv = setInterval(() => { ticks++; }, 15);
    const run = startRaw(`
finally_ran = False
try:
    while True:
        pass
finally:
    finally_ran = True
`);
    await wait(220);
    const loopTicks = ticks;
    const t0 = performance.now();
    await mp.replProcessCharWithAsyncify(0x03);
    await run.done;
    const elapsed = performance.now() - t0;
    clearInterval(iv);
    const res = parseRawResponse(run.chunk());
    check("setInterval keeps ticking during a tight loop", loopTicks >= 2, `ticks=${loopTicks}`);
    check("Ctrl-C ends while True: pass",
        res !== null && res.stderr.includes("KeyboardInterrupt") && elapsed < 250,
        `elapsed=${elapsed.toFixed(1)}ms`);

    const after = await execRaw(`print("after_tight", finally_ran, 6 * 7)\n`);
    check("try/finally ran on tight loop and prompt runs next program",
        after.stdout.trim() === "after_tight True 42" && after.stderr === "");
}

// Also test except KeyboardInterrupt catching Ctrl-C around a tight loop.
{
    const run = startRaw(`
caught_tight = False
try:
    while True:
        pass
except KeyboardInterrupt:
    caught_tight = True
print("caught_tight", caught_tight)
`);
    await wait(120);
    await mp.replProcessCharWithAsyncify(0x03);
    await run.done;
    const res = parseRawResponse(run.chunk());
    check("except KeyboardInterrupt catches Ctrl-C on a tight loop",
        res !== null && res.stdout.trim() === "caught_tight True" && res.stderr === "");
}

// 5. A timer queued during a tight loop does NOT run mid-bytecode, and is
//    delivered in order, once, when the program ends without sleeping again.
{
    const res = await execRaw(`
import _wasm_bridge, time
events = []
_wasm_bridge.timer_start(11, 15, False, lambda: events.append("t11"))
_wasm_bridge.timer_start(12, 30, False, lambda: events.append("t12"))
t0 = time.ticks_ms()
while time.ticks_diff(time.ticks_ms(), t0) < 160:
    pass
mid = list(events)
events.append("loop_end")
print("mid_count", len(mid))
`);
    check("timers queued during a tight loop do not run mid-bytecode",
        res.stdout.trim() === "mid_count 0" && res.stderr === "",
        `stdout=${res.stdout} stderr=${res.stderr}`);

    await wait(50);
    const verify = await execRaw(`print("events", events)\n`);
    check("timers queued during a tight loop are delivered once in order afterwards",
        verify.stdout.trim() === "events ['loop_end', 't11', 't12']" && verify.stderr === "",
        `stdout=${verify.stdout}`);
}

// 6. time.sleep inside a timer callback (both idle-dispatched and queue-delivered)
//    and inside synchronous runPython still works without suspending.
{
    await execRaw(`
import _wasm_bridge, time
cb_slept = []
def timer_with_sleep(tag):
    def cb():
        t0 = time.ticks_ms()
        time.sleep_ms(12)
        _wasm_bridge.sleep_ms(8)
        cb_slept.append((tag, time.ticks_diff(time.ticks_ms(), t0)))
    return cb

# Queue-delivered: comes due while time.sleep_ms(50) is suspended.
_wasm_bridge.timer_start(21, 10, False, timer_with_sleep("queued"))
time.sleep_ms(50)

# Idle-dispatched: fires after this command returns to the event loop.
_wasm_bridge.timer_start(22, 15, False, timer_with_sleep("idle"))
`);
    await wait(80);
    const res = await execRaw(`print(len(cb_slept), cb_slept[0][0], cb_slept[0][1] >= 15, cb_slept[1][0], cb_slept[1][1] >= 15)\n`);
    check("time.sleep and _wasm_bridge.sleep_ms work inside timer callbacks",
        res.stdout.trim() === "2 queued True idle True" && res.stderr === "",
        `stdout=${res.stdout} stderr=${res.stderr}`);

    mp.runPython(`
import time, _wasm_bridge
t0 = time.ticks_ms()
time.sleep(0.015)
_wasm_bridge.sleep_ms(10)
sync_elapsed = time.ticks_diff(time.ticks_ms(), t0)
`);
    const syncElapsed = mp.globals.get("sync_elapsed");
    check("time.sleep and _wasm_bridge.sleep_ms work inside synchronous runPython",
        syncElapsed >= 20,
        `syncElapsed=${syncElapsed}`);
}

// 7. HTTP server cases:
//    - A timer queued during a tight loop in replProcessCharWithAsyncify can
//      suspend in _wasm_bridge.http_get during the REPL exit drain.
//    - Ctrl-C while _wasm_bridge.http_get is waiting on a slow response aborts
//      the fetch and raises KeyboardInterrupt rather than OSError.
{
    let slowArrivedResolve;
    const slowArrived = new Promise((resolve) => { slowArrivedResolve = resolve; });
    let slowAborted = false;
    const slowTimers = new Set();

    const server = http.createServer((req, res) => {
        if (req.url === "/slow") {
            slowArrivedResolve();
            req.on("close", () => {
                if (!res.writableEnded) {
                    slowAborted = true;
                }
            });
            const t = setTimeout(() => {
                slowTimers.delete(t);
                if (!res.destroyed) {
                    res.writeHead(200, { "Content-Type": "text/plain" });
                    res.end("too-late");
                }
            }, 10_000);
            slowTimers.add(t);
            return;
        }
        res.writeHead(200, { "Content-Type": "text/plain" });
        res.end(`ok:${req.url}`);
    });
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    const { port } = server.address();
    const baseUrl = `http://127.0.0.1:${port}`;

    try {
        await execRaw(`
import _wasm_bridge, time
repl_drain_fetch = []
def drain_fetch():
    status, body, _ = _wasm_bridge.http_get("${baseUrl}/repl-drain")
    repl_drain_fetch.append((status, body))
_wasm_bridge.timer_start(31, 15, False, drain_fetch)
t0 = time.ticks_ms()
while time.ticks_diff(time.ticks_ms(), t0) < 120:
    pass
`);
        const drainRes = await execRaw(`print(repl_drain_fetch)\n`);
        check("queued callback during REPL exit drain can call _wasm_bridge.http_get",
            drainRes.stdout.trim() === "[(200, b'ok:/repl-drain')]" && drainRes.stderr === "",
            `stdout=${drainRes.stdout} stderr=${drainRes.stderr}`);

        const run = startRaw(`
import _wasm_bridge
fetch_exc = None
try:
    _wasm_bridge.http_get("${baseUrl}/slow")
except BaseException as exc:
    fetch_exc = type(exc).__name__
    raise
`);
        await slowArrived;
        await wait(25);
        const t0 = performance.now();
        await mp.replProcessCharWithAsyncify(0x03);
        await run.done;
        const elapsed = performance.now() - t0;
        await wait(30);
        const res = parseRawResponse(run.chunk());
        check("Ctrl-C ends _wasm_bridge.http_get promptly with KeyboardInterrupt",
            res !== null && res.stderr.includes("KeyboardInterrupt") && !res.stderr.includes("OSError") && elapsed < 300,
            `elapsed=${elapsed.toFixed(1)}ms stderr=${res?.stderr}`);
        check("Ctrl-C aborts the in-flight HTTP request", slowAborted === true);

        const afterFetch = await execRaw(`
status, body, _ = _wasm_bridge.http_get("${baseUrl}/after-abort")
print(fetch_exc, status, body)
`);
        check("http_get saw KeyboardInterrupt (not OSError) and subsequent http_get succeeds",
            afterFetch.stdout.trim() === "KeyboardInterrupt 200 b'ok:/after-abort'" && afterFetch.stderr === "",
            `stdout=${afterFetch.stdout} stderr=${afterFetch.stderr}`);

        // One press that lands while a timer's callback waits, inside the
        // program's own sleep, stops the program and not just the callback,
        // and nothing of it is left for the next program.
        for (const [how, start, stop] of [
            ["bridge timer", "_wasm_bridge.timer_start(32, 20, True, cb)", "_wasm_bridge.timer_cancel(32)"],
            ["multimer", "tm = multimer.every(20, cb)", "tm.deinit()"],
        ]) {
            for (const [what, body] of [
                ["sleeps", "time.sleep_ms(400)"],
                ["fetches", `_wasm_bridge.http_get("${baseUrl}/slow")`],
            ]) {
                const pressed = startRaw(`
import _wasm_bridge, multimer, time
in_cb = False
ran_on = False
def cb(*a):
    global in_cb
    in_cb = True
    print("IN-CALLBACK")
    ${body}
${start}
try:
    for _ in range(10):
        time.sleep_ms(50)
    ran_on = True
finally:
    ${stop}
`);
                while (!pressed.chunk().includes("IN-CALLBACK")) {
                    await wait(5);
                }
                await wait(60);
                const at = performance.now();
                await mp.replProcessCharWithAsyncify(0x03);
                await pressed.done;
                const took = performance.now() - at;
                const ended = parseRawResponse(pressed.chunk());
                check(`one Ctrl-C while a ${how} callback ${what} stops the program`,
                    ended !== null && ended.stderr.includes("KeyboardInterrupt") && took < 300,
                    `took=${took.toFixed(1)}ms ${pressed.chunk()}`);
                const next = await execRaw(`
for _ in range(5):
    time.sleep_ms(10)
print(in_cb, ran_on)
`);
                check("the next program isn't stopped by that press",
                    next.stdout.trim() === "True False" && next.stderr === "",
                    `stdout=${next.stdout} stderr=${next.stderr}`);
            }
        }

        // A press that stops a callback after the program has ended has no
        // program to stop, so the next one runs.
        await execRaw(`
idle_ended = False
def idle_cb():
    global idle_ended
    _wasm_bridge.sleep_ms(400)
    idle_ended = True
_wasm_bridge.timer_start(33, 20, False, idle_cb)
`);
        await wait(80);
        await mp.replProcessCharWithAsyncify(0x03);
        await wait(30);
        const idle = await execRaw(`
for _ in range(5):
    time.sleep_ms(10)
print(idle_ended)
`);
        check("Ctrl-C in an idle callback ends it and leaves the next program alone",
            idle.stdout.trim() === "False" && idle.stderr === "",
            `stdout=${idle.stdout} stderr=${idle.stderr}`);

        const idleStart = rawOut.length;
        await execRaw(`
import micropython
idle_protected_done = False
def idle_protected_cb():
    global idle_protected_done
    micropython.kbd_intr(-1)
    print("idle callback with interrupts disabled")
    _wasm_bridge.sleep_ms(400)
    idle_protected_done = True
_wasm_bridge.timer_start(34, 20, False, idle_protected_cb)
`);
        while (!rawOut.slice(idleStart).includes("idle callback with interrupts disabled")) {
            await wait(5);
        }
        await mp.replProcessCharWithAsyncify(0x03);
        const protectedIdle = await execRaw(`print(idle_protected_done)\n`);
        check("Ctrl-C leaves an idle callback running when it disables interrupts",
            protectedIdle.stdout.trim() === "True" && protectedIdle.stderr === "",
            `stdout=${protectedIdle.stdout} stderr=${protectedIdle.stderr}`);
    } finally {
        for (const t of slowTimers) {
            clearTimeout(t);
        }
        server.closeAllConnections?.();
        await new Promise((resolve) => server.close(resolve));
    }
}

console.log("interrupt: ok");
process.exit(0);
