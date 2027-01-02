# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check that I2SOut.pause() raises when the pump fails to park."""

from array import array

import audiocore
import audiopump
import audioutility
import retarget_stub

assert audiopump.driver() == "pthread"
sample = audiocore.RawSample(array("h", [0] * 4800), sample_rate=48000)
with audioutility.I2SOut(1, 0, 9, sink="/dev/null") as out:
    out.play(sample, loop=True)
    retarget_stub.arm_park_timeout()
    try:
        out.pause()
    except RuntimeError as exc:
        assert str(exc) == "Audio pump did not park", exc
    else:
        raise AssertionError("pause reported success without a park")
    assert out.playing and not out.paused

    out.pause()
    assert out.paused
    out.resume()
    assert not out.paused
print("PASS: an unacknowledged park leaves the output playing")
