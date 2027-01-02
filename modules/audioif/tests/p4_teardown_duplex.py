# SPDX-FileCopyrightText: 2027 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Reopen capture at another rate after a duplex output times out on deinit."""

import time

import _audioif
import audiopump

from p4_teardown_writer import BCLK, DIN, DOUT, MCLK, RATE, WS, output, start_writer


def capture(rate):
    _audioif.rx_open(0, BCLK, WS, DOUT, DIN, rate, mclk=MCLK, ring=20000, take=2)
    try:
        time.sleep_ms(70)
        captured, dropped, waiting = _audioif.rx_stats()
        assert captured > 0 and dropped == 0 and waiting > 0, _audioif.rx_stats()
        assert _audioif.rx_read(bytearray(1024)) == 1024
        print("CAPTURE: %d Hz, %d frames, %d dropped" % (rate, captured, dropped))
    finally:
        _audioif.rx_close()


def run():
    out = output(duplex=True)
    try:
        capture(RATE)
        sink = start_writer(out, 10)
        start = time.ticks_ms()
        out.deinit()
        elapsed = time.ticks_diff(time.ticks_ms(), start)
        assert 4900 <= elapsed < 6500, "expected join timeout, got %d ms" % elapsed
        assert audiopump.running() and _audioif.i2s_sink_bytes() == sink, (
            "writer returned before the recorder reopen")
        print("FIXTURE: deinit took %d ms, state %s" % (elapsed, _audioif.i2s_state()))
        try:
            capture(2 * RATE)
        except ValueError as exc:
            print("FAIL: recorder reopen at %d Hz: %s" % (2 * RATE, exc))
            raise
        print("PASS: recorder reopened at %d Hz" % (2 * RATE))
    finally:
        audiopump.stop()
        assert audiopump.join(11000), "fixture writer did not exit"
        out.deinit()
