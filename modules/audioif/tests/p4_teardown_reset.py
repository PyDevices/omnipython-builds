# SPDX-FileCopyrightText: 2027 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Time a soft reset during a native I2S write and test the next output.

Call arm() from the REPL, then send Ctrl-D immediately. Time from Ctrl-D
to the soft reboot banner and check it is under 1 s. Return to the REPL
and call after_reset() to check cleanup and run a bounded playback.
"""

import time

import _audioif
import audiopump

from p4_teardown_writer import RATE, output, sample, start_writer

_out = None


def arm():
    global _out
    _out = output()
    try:
        start_writer(_out, 10)
    except BaseException:
        _out.deinit()
        raise


def after_reset():
    assert _audioif.i2s_state() is None, _audioif.i2s_state()
    assert not audiopump.running(), "old writer still running"
    out = output()
    try:
        sink = _audioif.i2s_sink_bytes()
        out.play(sample(RATE // 4, RATE))
        time.sleep_ms(350)
        written = _audioif.i2s_sink_bytes() - sink
        assert written >= RATE, "new writer returned %d bytes" % written
        assert not out.playing, "new one-shot did not finish"
        starved = out.starved()
        assert starved == 0, "new output starved by %d bytes" % starved
        print("PASS: new output wrote %d bytes, starved %d" % (written, starved))
    finally:
        out.deinit()
    assert _audioif.i2s_state() is None, _audioif.i2s_state()
