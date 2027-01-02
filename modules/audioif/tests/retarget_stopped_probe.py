# SPDX-FileCopyrightText: 2027 PyDevices
#
# SPDX-License-Identifier: MIT

"""Check I2SOut.retarget() when playback ends before the pump can swap tails."""

from array import array
import sys
import time

import audiocore
import audiopump
import audioutility
import retarget_stub


def expect_error(call, message):
    try:
        call()
    except RuntimeError as error:
        print("observed RuntimeError(%r)" % str(error))
        assert str(error) == message, (str(error), message)
        return error
    else:
        raise AssertionError("expected RuntimeError(%r)" % message)


def wait_for(condition, message):
    deadline = time.ticks_add(time.ticks_ms(), 2000)
    while not condition():
        assert time.ticks_diff(deadline, time.ticks_ms()) > 0, message
        time.sleep_ms(1)


def wait_for_end():
    # Reading out.playing would reap the pump before retarget() can see it.
    wait_for(lambda: not audiopump.running(), "one-shot did not end")


def check_stopped(out, sample):
    expect_error(lambda: out.retarget(sample), "Not playing")
    # Check the state before a playing read can reap anything.
    expect_error(out.pause, "Not playing")
    assert not out.playing and not out.paused and not audiopump.running()
    out.play(sample, loop=True)
    assert audiopump.running() and out.playing


print("Interpreter:", sys.executable)
old_frames = array("h", [100] * 800)
new_frames = array("h", [200] * 400)
old = audiocore.RawSample(old_frames, sample_rate=8000)
new = audiocore.RawSample(new_frames, sample_rate=8000)
assert audiopump.driver() == "pthread" and audiopump.threaded(), "expected the pthread pump"

# The unarmed stub forwards to the real pump in both cases.
with audioutility.I2SOut(1, 0, 9) as out:
    out.play(old, loop=True)
    wait_for(audiopump.now, "loop did not start")
    assert audiopump.running()
    out.retarget(new, loop=False)
    wait_for_end()
    frames = audiopump.now()
    # Each lap of the old tail contributes 800 frames. Only the new tail can
    # contribute the final 400 frames and end playback.
    assert frames % len(old_frames) == len(new_frames), ("replacement did not play", frames)
    print("Live retarget played the replacement (%d total frames)" % frames)

    out.play(old)
    wait_for_end()
    assert audiopump.now() == len(old_frames), "one-shot did not play in full"
    print("Real pump reached EOF (%d frames)" % len(old_frames))
    check_stopped(out, new)
print("PASS real pump retarget after EOF")

with audioutility.I2SOut(1, 0, 9) as out:
    out.play(old, loop=True)
    injected = RuntimeError("injected retarget failure")
    retarget_stub.arm(injected)
    print("Running pump")
    assert expect_error(lambda: out.retarget(new), str(injected)) is injected
    assert out.playing
    out.retarget(new, loop=True)
    assert out.playing

    out.play(old)
    wait_for_end()
    retarget_stub.arm(RuntimeError(str(injected)))
    print("Stopped pump")
    check_stopped(out, new)
print("PASS I2SOut retarget after the pump stops")
