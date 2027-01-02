# SPDX-FileCopyrightText: 2027 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Try opening a second recorder in the first recorder's teardown wait."""

import micropython
import time

import _audioif
import audiopump

from p4_teardown_writer import BCLK, DIN, DOUT, MCLK, RATE, WS, output, sample, start_writer


def open_capture(rate):
    _audioif.rx_open(0, BCLK, WS, DOUT, DIN, rate, mclk=MCLK, ring=20000, take=2)


def run():
    out = output(duplex=True)
    phase = 0
    inner_opened = False
    probe_error = None

    def nested(_):
        nonlocal inner_opened, probe_error
        if phase != 1:
            return
        dma = _audioif.i2s_dma_bytes()
        time.sleep_ms(12)
        if _audioif.i2s_dma_bytes() != dma or not audiopump.running():
            return
        print("FIXTURE: nested callback saw stopped DMA and a live writer")
        deadline = time.ticks_add(time.ticks_ms(), 120)
        while audiopump.running() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
            time.sleep_ms(1)
        if audiopump.running():
            return
        # An invalid buffer tests the guard without changing channel state
        # even when this probe runs against firmware without the fix.
        try:
            _audioif.rt_probe(None)
        except (TypeError, ValueError) as exc:
            probe_error = exc
        try:
            open_capture(2 * RATE)
            inner_opened = True
        except (RuntimeError, ValueError) as exc:
            print("Nested capture refused:", exc)

    try:
        start_writer(out, 10)
        out.deinit()
        assert audiopump.running(), "expected deinit to time out"
        phase = 1
        micropython.schedule(nested, None)
        try:
            open_capture(2 * RATE)
        except ValueError as exc:
            assert str(probe_error) == "I2S teardown in progress", repr(probe_error)
            print("PASS: round-trip probe refused during teardown")
            assert inner_opened and "capture already open" in str(exc), exc
            time.sleep_ms(40)
            frames, dropped, waiting = _audioif.rx_stats()
            assert frames > 0 and dropped == 0 and waiting > 0, _audioif.rx_stats()
            assert _audioif.rx_read(bytearray(512)) == 512
            print("PASS: nested capture kept its ring and returned frames at 48000 Hz")
        else:
            assert not inner_opened, "both capture calls returned successfully"
            raise AssertionError("nested capture did not claim the ring during the wait")
        finally:
            phase = 2
    finally:
        _audioif.rx_close()
        audiopump.stop()
        assert audiopump.join(11000)
        out.deinit()


def stop():
    """Replace the writer from inside the five-second output stop join."""
    out = output()
    replacement_done = False

    def replace(_):
        nonlocal replacement_done
        assert audiopump.join(2000), "old writer did not finish"
        audiopump.spawn(sample(RATE // 100, RATE), 1, bytearray(audiopump.STATUS_BYTES))
        deadline = time.ticks_add(time.ticks_ms(), 500)
        while audiopump.running() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
            time.sleep_ms(1)
        replacement_done = not audiopump.running()

    try:
        start_writer(out, 1)
        micropython.schedule(replace, None)
        out.stop()
        assert replacement_done, "replacement did not run inside stop"
        try:
            audiopump.spawn(sample(RATE // 100, RATE), 1, bytearray(audiopump.STATUS_BYTES))
        except ValueError as exc:
            assert "already spawned" in str(exc), exc
        else:
            raise AssertionError("output stop joined its replacement")
        print("PASS: output stop left the replacement for its caller")
    finally:
        audiopump.stop()
        assert audiopump.join(11000)
        out.deinit()
