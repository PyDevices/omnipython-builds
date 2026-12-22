// A host callback can arrive while Asyncify holds a suspended Python stack.
// Exercise a sleeping script, a VM-hook yield and the asyncio timer's entry.
import assert from "node:assert/strict";
import path from "node:path";

const dir = path.resolve(process.argv[2]);
const { loadMicroPython } = await import(path.join(dir, "micropython.mjs"));
const mp = await loadMicroPython();

let callbacks;
let finish;
let resume;
mp.registerJsModule("test_wait", {
    promise: () => new Promise((resolve) => { resume = resolve; }),
});
mp.registerJsModule("test_host", {
    schedule(syncCallback, asyncCallback) {
        callbacks = Promise.all([
            Promise.resolve().then(() => syncCallback("promise")),
            new Promise((resolve, reject) => {
                setTimeout(() => Promise.resolve().then(asyncCallback).then(resolve, reject), 0);
            }),
        ]);
        // Observe any early rejection while the script is still running.
        callbacks.catch(() => {});
    },
    finished() {
        finish();
    },
});

mp.runPython(`
import asyncio, time
import test_host, test_wait

def sync_callback(label):
    assert phase == "finished", "host callback entered a suspended script"
    return label

async def async_callback():
    assert phase == "finished", "host coroutine entered a suspended script"
    time.sleep_ms(1)
    return "timer"

async def awaiting_callback():
    value = await test_wait.promise()
    assert phase == "finished", "promise resumed Python while it was suspended"
    return value
`);

async function check(label, body) {
    mp.runPython('phase = "running"');
    await body();
    assert.deepEqual(await callbacks, ["promise", "timer"]);
    console.log(`ok   ${label}`);
}

await check("host callbacks wait for runPythonAsync across multiple sleeps", () =>
    mp.runPythonAsync(`
test_host.schedule(sync_callback, async_callback)
time.sleep_ms(40)
time.sleep_ms(40)
phase = "finished"
`),
);

await check("host callbacks wait for a tight-loop VM-hook yield", () =>
    mp.runPythonAsync(`
test_host.schedule(sync_callback, async_callback)
start = time.ticks_ms()
while time.ticks_diff(time.ticks_ms(), start) < 160:
    pass
phase = "finished"
`),
);

await check("host callbacks wait when the asyncio timer suspends", () => {
    const done = new Promise((resolve) => { finish = resolve; });
    mp.runPython(`
async def worker():
    global phase
    test_host.schedule(sync_callback, async_callback)
    time.sleep_ms(80)
    phase = "finished"
    test_host.finished()

asyncio.create_task(worker())
`);
    return done;
});

// Resume an already-started coroutine from a promise that settles while a
// different Python call is sleeping.
const awaiting = mp.globals.get("awaiting_callback")();
await Promise.resolve();
assert.equal(typeof resume, "function");
const sleeping = mp.runPythonAsync(`
phase = "running"
time.sleep_ms(40)
phase = "finished"
`);
assert.throws(() => mp.globals.get("sync_callback"), /MicroPython is suspended in Asyncify/);
const queued = mp.runPythonAsync('assert phase == "finished"');
resume("resumed");
await sleeping;
await queued;
assert.equal(await awaiting, "resumed");
console.log("ok   promise settlement waits before resuming a Python coroutine");

assert.equal(mp.globals.get("sync_callback")("direct JS"), "direct JS");
