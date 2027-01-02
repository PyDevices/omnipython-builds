# SPDX-FileCopyrightText: 2027 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Set up a bounded long I2S write on the Waveshare Wi-Fi 6 Dev Kit."""

import array
import time

import _audioif
import audiocore
import audiopump
import audioutility

RATE = 24000
FRAME = 4
BCLK, WS, DOUT, MCLK, DIN = 12, 10, 9, 13, 11


def output(duplex=False):
    return audioutility.I2SOut(BCLK, WS, DOUT, main_clock=MCLK,
                               sample_rate=RATE, data_in=DIN if duplex else None)


def sample(frames, rate):
    return audiocore.RawSample(array.array("h", bytes(frames * FRAME)),
                               sample_rate=rate, channel_count=2)


def start_writer(out, seconds):
    # Keep I2SOut's clock at RATE. The raw pump sees the whole one-shot
    # as one 10 ms chunk, so the driver is inside a single write.
    long = sample(seconds * RATE, seconds * RATE * 100)
    out.play(sample(RATE // 100, RATE), loop=True)
    out.pause()
    audiopump.stop()
    assert audiopump.join(1000), "setup writer did not stop"
    out.resume()
    sink = _audioif.i2s_sink_bytes()
    wire = _audioif.i2s_dma_bytes()
    audiopump.spawn(long, 1, bytearray(audiopump.STATUS_BYTES), sink=True)
    time.sleep_ms(150)
    clocked = _audioif.i2s_dma_bytes() - wire
    written = _audioif.i2s_sink_bytes() - sink
    assert audiopump.running() and written == 0 and clocked >= RATE * FRAME // 10, (
        "expected blocked write, sink +%d, DMA +%d" % (written, clocked))
    print("FIXTURE: writer blocked, sink +%d, DMA +%d" % (written, clocked))
    return sink
