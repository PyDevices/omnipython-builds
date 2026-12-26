# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check machine.I2S on an ESP32-S3 build that has PSRAM.

Run on a LILYGO T-Watch S3 with
`mcuctl run -d COM52 --follow --timeout 120 tests/esp32/i2s_s3_psram_check.py`.
It plays about 3 seconds of a quiet 440 Hz tone through the MAX98357A on I2S1,
first with blocking writes and then with irq() and non-blocking writes. It
records 2 seconds from the PDM microphone on I2S0 with readinto(). With a
file write to flash under the last tone, it also checks that DMA keeps
playing then. Before the fix, constructing machine.I2S raised OSError(-258,
ESP_ERR_INVALID_ARG); the console said "user context not in internal RAM".
The recording is left in /i2s_rec.pcm: 16 kHz, mono, 16-bit.
"""

import array
import math
import os
import time

from machine import I2S, Pin

# Change these to match your setup.
AMP_BCLK, AMP_WS, AMP_DOUT = 48, 15, 46
MIC_CLK, MIC_DATA = 44, 47
RATE = 16000
AMPLITUDE = 600  # about -35 dBFS: quiet
BLOCK_SECONDS = 1.5
IRQ_SECONDS = 0.5
IRQ_BUFFERS = 3
RECORD_SECONDS = 2
FLASH_WRITE_BYTES = 65536
TOLERANCE = 0.10

failures = []


def check(name, ok, detail):
    print(("ok   " if ok else "FAIL ") + name + ": " + detail)
    if not ok:
        failures.append(name)


def tone(seconds):
    n = int(RATE * seconds)
    data = array.array("h", bytes(n * 4))
    k = 2 * math.pi * 440 / RATE
    for i in range(n):
        data[2 * i] = data[2 * i + 1] = int(AMPLITUDE * math.sin(k * i))
    return data


def power_amp(on):
    # The amplifier's supply rail is switched by the board's own config.
    try:
        import board_config

        board_config.audio_power(on)
    except ImportError:
        pass


def play():
    dac = I2S(1, sck=Pin(AMP_BCLK), ws=Pin(AMP_WS), sd=Pin(AMP_DOUT), mode=I2S.TX,
              bits=16, format=I2S.STEREO, rate=RATE, ibuf=8000)
    try:
        # Blocking writes.
        raw = memoryview(bytes(tone(BLOCK_SECONDS)))
        asked = len(raw)
        t0 = time.ticks_ms()
        sent = 0
        while sent < asked:
            sent += dac.write(raw[sent:sent + 4000])
        ms = time.ticks_diff(time.ticks_ms(), t0)
        want = BLOCK_SECONDS * 1000
        check("blocking write", sent == asked and 0.8 * want <= ms <= (1 + TOLERANCE) * want,
              "%d of %d bytes in %d ms (tone is %d ms)" % (sent, asked, ms, want))

        # Non-blocking writes: the irq callback runs once each buffer is out.
        fired = [0]

        def done(_):
            fired[0] += 1

        dac.irq(done)
        chunk = bytes(tone(IRQ_SECONDS))
        t0 = time.ticks_ms()
        sent = 0
        for n in range(1, IRQ_BUFFERS + 1):
            sent += dac.write(chunk)
            t1 = time.ticks_ms()
            while fired[0] < n and time.ticks_diff(time.ticks_ms(), t1) < 3000:
                time.sleep_ms(5)
        ms = time.ticks_diff(time.ticks_ms(), t0)
        want = IRQ_BUFFERS * IRQ_SECONDS * 1000
        check("irq write", sent == IRQ_BUFFERS * len(chunk) and fired[0] == IRQ_BUFFERS
              and 0.8 * want <= ms <= (1 + TOLERANCE) * want,
              "%d of %d bytes, %d of %d callbacks, %d ms (tone is %d ms)"
              % (sent, IRQ_BUFFERS * len(chunk), fired[0], IRQ_BUFFERS, ms, want))

        # A flash write while the DMA plays one long buffer: the callback must
        # still arrive on time, as the IRAM-safe interrupt handler promises.
        fired[0] = 0
        chunk = bytes(tone(2))
        t0 = time.ticks_ms()
        dac.write(chunk)
        with open("/i2s_flash_row.bin", "wb") as f:
            f.write(bytes(FLASH_WRITE_BYTES))
        wrote_ms = time.ticks_diff(time.ticks_ms(), t0)
        while fired[0] < 1 and time.ticks_diff(time.ticks_ms(), t0) < 6000:
            time.sleep_ms(5)
        ms = time.ticks_diff(time.ticks_ms(), t0)
        os.remove("/i2s_flash_row.bin")
        check("flash write under playback", fired[0] == 1 and ms <= (1 + TOLERANCE) * 2000 + 200,
              "%d byte file in %d ms, 2000 ms tone done in %d ms, %d callback"
              % (FLASH_WRITE_BYTES, wrote_ms, ms, fired[0]))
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
    lo, hi = min(samples), max(samples)
    mean = sum(samples) / len(samples)
    rms = (sum((s - mean) ** 2 for s in samples) / len(samples)) ** 0.5
    distinct = len(set(samples))
    want = RECORD_SECONDS * 1000
    check("PDM record", got == len(buf) and distinct > 16 and rms > 1
          and (1 - TOLERANCE) * want <= ms <= (1 + TOLERANCE) * want,
          "%d of %d bytes in %d ms (want %d), after 250 ms: min %d max %d noise rms %.1f, %d distinct values"
          % (got, len(buf), ms, want, lo, hi, rms, distinct))


power_amp(True)
for step in (play, record):
    try:
        step()
    except Exception as e:
        check(step.__name__ + " (construct)", False, "%s: %s" % (type(e).__name__, e))
power_amp(False)
print(("PASS" if not failures else "FAIL") + " i2s_s3_psram_check: " + (", ".join(failures) or "all rows"))
