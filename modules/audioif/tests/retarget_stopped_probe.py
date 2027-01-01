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


print("Interpreter:", sys.executable)
old = audiocore.RawSample(array("h", [100] * 800), sample_rate=8000)
new = audiocore.RawSample(array("h", [200] * 800), sample_rate=8000)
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
    # Reading out.playing would reap the pump before retarget() can see it.
    deadline = time.ticks_add(time.ticks_ms(), 2000)
    while audiopump.running():
        assert time.ticks_diff(deadline, time.ticks_ms()) > 0, "one-shot did not end"
        time.sleep_ms(1)
    retarget_stub.arm(RuntimeError(str(injected)))
    print("Stopped pump")
    expect_error(lambda: out.retarget(new), "Not playing")
    # Check the state before a playing read can reap anything.
    expect_error(out.pause, "Not playing")
    assert not out.playing and not out.paused
    out.play(new, loop=True)
    assert out.playing
print("PASS I2SOut retarget after the pump stops")
