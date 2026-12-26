# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check machine.I2S on an ESP32-S3 build that has PSRAM.

Run on a LILYGO T-Watch S3 with
`mcuctl run -d COM52 --follow --timeout 120 tests/esp32/i2s_s3_psram_check.py`.
It plays a quiet tone through the MAX98357A on I2S1 with blocking and irq()
writes, with a flash write under the last one, then records 2 seconds from the
PDM microphone on I2S0 into /i2s_rec.pcm (16 kHz, mono, 16-bit), and runs both
through asyncio streams. Without the fix, constructing machine.I2S raises
OSError(-258, ESP_ERR_INVALID_ARG).
"""

import array
import asyncio
import math
import os
import select
import time

import board_config
from machine import I2S, Pin

# Change these to match your setup.
AMP_BCLK, AMP_WS, AMP_DOUT = 48, 15, 46
MIC_CLK, MIC_DATA = 44, 47
RATE, AMPLITUDE = 16000, 600  # 600 is about -35 dBFS: quiet
BLOCK_SECONDS, IRQ_SECONDS, IRQ_BUFFERS = 1.5, 0.5, 3
RECORD_SECONDS, FLASH_WRITE_BYTES, FLASH_TONE_SECONDS = 2, 65536, 2

failures = []
fired = [0]


def check(name, ok, detail):
    print(("ok   " if ok else "FAIL ") + name + ": " + detail)
    if not ok:
        failures.append(name)


def on_time(ms, want, low=0.8):
    return low * want <= ms <= 1.1 * want


def tone(seconds):
    n = int(RATE * seconds)
    data = array.array("h", bytes(n * 4))
    k = 2 * math.pi * 440 / RATE
    for i in range(n):
        data[2 * i] = data[2 * i + 1] = int(AMPLITUDE * math.sin(k * i))
    return bytes(data)


def wait_for(count, t0, limit_ms):
    while fired[0] < count and time.ticks_diff(time.ticks_ms(), t0) < limit_ms:
        time.sleep_ms(5)
    return time.ticks_diff(time.ticks_ms(), t0)


def play():
    dac = I2S(1, sck=Pin(AMP_BCLK), ws=Pin(AMP_WS), sd=Pin(AMP_DOUT), mode=I2S.TX,
              bits=16, format=I2S.STEREO, rate=RATE, ibuf=8000)
    try:
        raw = memoryview(tone(BLOCK_SECONDS))
        t0, sent = time.ticks_ms(), 0
        while sent < len(raw):
            sent += dac.write(raw[sent:sent + 4000])
        ms = time.ticks_diff(time.ticks_ms(), t0)
        want = BLOCK_SECONDS * 1000
        check("blocking write", sent == len(raw) and on_time(ms, want),
              "%d of %d bytes in %d ms (tone is %d ms)" % (sent, len(raw), ms, want))
        # Non-blocking writes: the irq callback runs once each buffer is out.
        def done(_):
            fired[0] += 1

        dac.irq(done)
        chunk = tone(IRQ_SECONDS)
        t0 = time.ticks_ms()
        sent = 0
        for n in range(1, IRQ_BUFFERS + 1):
            sent += dac.write(chunk)
            wait_for(n, time.ticks_ms(), 3000)
        ms = time.ticks_diff(time.ticks_ms(), t0)
        want = IRQ_BUFFERS * IRQ_SECONDS * 1000
        check("irq write", sent == IRQ_BUFFERS * len(chunk) and fired[0] == IRQ_BUFFERS and on_time(ms, want),
              "%d of %d bytes, %d of %d callbacks, %d ms (tone is %d ms)"
              % (sent, IRQ_BUFFERS * len(chunk), fired[0], IRQ_BUFFERS, ms, want))
        # A flash write under one long buffer: playback must complete and the callback run.
        # The time is only printed: a write's own duration varies and blocks the callback.
        fired[0] = 0
        t0 = time.ticks_ms()
        buf = tone(FLASH_TONE_SECONDS)  # write() only queues a pointer: keep it alive
        dac.write(buf)
        with open("/i2s_flash_row.bin", "wb") as f:
            f.write(bytes(FLASH_WRITE_BYTES))
        ms = wait_for(1, t0, 8000)
        del buf
        os.remove("/i2s_flash_row.bin")
        check("flash write under playback", fired[0] == 1,
              "%d byte file written, %d ms tone done in %d ms, %d callback"
              % (FLASH_WRITE_BYTES, FLASH_TONE_SECONDS * 1000, ms, fired[0]))
    finally:
        dac.deinit()


def record():
    mic = I2S(0, sck=Pin(MIC_CLK), sd=Pin(MIC_DATA), mode=I2S.PDM_RX, bits=16,
              format=I2S.MONO, rate=RATE, ibuf=8000)
    try:
        buf = bytearray(RATE * 2 * RECORD_SECONDS)
        t0 = time.ticks_ms()
        got = mic.readinto(buf)
        ms = time.ticks_diff(time.ticks_ms(), t0)
    finally:
        mic.deinit()
    with open("/i2s_rec.pcm", "wb") as f:
        f.write(buf)
    # The filter's start-up transient is in the first quarter second: judge the rest.
    samples = array.array("h", buf)[RATE // 4:]
    distinct, span = len(set(samples)), max(samples) - min(samples)
    want = RECORD_SECONDS * 1000
    check("PDM record", got == len(buf) and distinct > 16 and span > 16 and on_time(ms, want, 0.9),
          "%d of %d bytes in %d ms (want %d), %d distinct values spanning %d"
          % (got, len(buf), ms, want, distinct, span))


async def stream_rows(dac):
    # The first poll puts the object in asyncio mode (and reads the DMA status), so
    # write() takes only what the DMA buffers hold and drain() has to wait to poll.
    p = select.poll()
    p.register(dac, select.POLLOUT)
    p.poll(0)
    out = asyncio.StreamWriter(dac)
    buf = tone(1)
    t0 = time.ticks_ms()
    out.write(buf)
    first = len(buf) - len(out.out_buf)
    t1 = time.ticks_ms()
    await out.drain()
    waited = time.ticks_diff(time.ticks_ms(), t1)
    ms = time.ticks_diff(time.ticks_ms(), t0)
    check("asyncio write", 0 < first < len(buf) and waited > 100 and on_time(ms, 1000),
          "first write took %d of %d bytes, drain waited %d ms, %d ms in all (tone is 1000 ms)"
          % (first, len(buf), waited, ms))
    # Start the microphone only now: it buffers a quarter second while it waits.
    mic = I2S(0, sck=Pin(MIC_CLK), sd=Pin(MIC_DATA), mode=I2S.PDM_RX, bits=16,
              format=I2S.MONO, rate=RATE, ibuf=8000)
    try:
        inp = asyncio.StreamReader(mic)
        rec = bytearray(RATE * 2)
        t0, got = time.ticks_ms(), 0
        while got < len(rec):
            got += await inp.readinto(memoryview(rec)[got:])
        ms = time.ticks_diff(time.ticks_ms(), t0)
    finally:
        mic.deinit()
    check("asyncio read", on_time(ms, 1000, 0.9), "%d of %d bytes in %d ms (want 1000)" % (got, len(rec), ms))


def stream():
    dac = I2S(1, sck=Pin(AMP_BCLK), ws=Pin(AMP_WS), sd=Pin(AMP_DOUT), mode=I2S.TX,
              bits=16, format=I2S.STEREO, rate=RATE, ibuf=8000)
    try:
        asyncio.run(stream_rows(dac))
    finally:
        dac.deinit()


board_config.audio_power(True)  # the amplifier's supply rail
for step in (play, record, stream):
    try:
        step()
    except Exception as e:
        check(step.__name__ + " (construct)", False, "%s: %s" % (type(e).__name__, e))
board_config.audio_power(False)
print(("PASS" if not failures else "FAIL") + " i2s_s3_psram_check: " + (", ".join(failures) or "all rows"))
