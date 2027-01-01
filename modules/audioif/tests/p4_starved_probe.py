# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""`I2SOut.starved()` on a board: 0 while nothing starves, and it moves when
the pump really falls behind.

    mcuctl put -d COM4 tests/p4_starved_probe.py /p4_starved_probe.py
    mcuctl exec -d COM4 "import p4_starved_probe as p; p.run()"

The pins are the Waveshare ESP32-P4 Touch-LCD panel's (ES8311 on I2S 0); pass
others to `run()` for another board. Nothing is powered on the codec side, so
the probe is silent: the count is the DMA's business, not the speaker's.

Every leg prints PASS or FAIL and the last line is the tally.

The planted fault is `audiopump.park()`: the pump stops handing the DMA
anything for 200 ms while `I2SOut` still thinks it is playing, which is
exactly a pump that fell behind. If `starved()` stays near 0 through that,
every other leg's 0 means nothing. A pause is the opposite case, silence that
was asked for, and must not be counted.
"""

import array
import gc
import math
import time

import _audioif
import audiocore
import audiomixer
import audiopump
import audioutility
import synthio

RATE = 24000
FRAME = 4               # 16-bit stereo on the wire
FAILS = []


def check(name, ok, detail=""):
    print("%-48s %s %s" % (name, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILS.append(name)


def tone(hz=1000, rate=RATE):
    n = rate // hz
    buf = array.array("h", [0] * (2 * n))
    for i in range(n):
        v = int(3000 * math.sin(2 * math.pi * i / n))
        buf[2 * i] = v
        buf[2 * i + 1] = v
    return audiocore.RawSample(buf, sample_rate=rate, channel_count=2)


def watch(out, seconds, step_ms=100, between=None):
    """starved() every step: (all readings, whether it ever went down)."""
    seen = []
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < seconds * 1000:
        if between is not None:
            between()
        seen.append(out.starved())
        time.sleep_ms(step_ms)
    fell = any(b < a for a, b in zip(seen, seen[1:]))
    return seen, fell


def park_gap(out, name):
    before = out.starved()
    parked = audiopump.park(200000)
    time.sleep_ms(200)
    audiopump.unpark()
    # Read after writing has restarted so this also checks the booked gap.
    time.sleep_ms(100)
    planted = out.starved() - before
    lo, hi = RATE * FRAME * 150 // 1000, RATE * FRAME * 260 // 1000
    check(name, parked and lo <= planted <= hi,
          "%d bytes, %d ms" % (planted, planted * 1000 // (RATE * FRAME)))
    return planted


def slow_after_resume(out):
    # Render 128 frames per pull, with enough voices to miss DMA deadlines.
    # Compare the sink and wire clocks to prove the load actually ran slow.
    voices = 48
    mixer = audiomixer.Mixer(voice_count=voices, buffer_size=1024,
                            sample_rate=RATE, channel_count=2)
    notes = tuple(range(48, 60))
    for voice in mixer.voice:
        synth = synthio.Synthesizer(sample_rate=RATE, channel_count=2)
        synth.press(notes)
        voice.play(synth)
        voice.level = 1 / voices
    out.play(mixer)
    time.sleep_ms(200)
    out.pause()
    time.sleep_ms(150)
    held = out.starved()
    sink = _audioif.i2s_sink_bytes()
    wire = _audioif.i2s_dma_bytes()
    out.resume()
    time.sleep_ms(600)
    written = _audioif.i2s_sink_bytes() - sink
    missed = _audioif.i2s_dma_bytes() - wire - written
    counted = out.starved() - held
    margin = RATE * FRAME * 40 // 1000
    check("slow pump after resume: real gaps keep counting",
          written > 0 and missed >= 2 * margin and counted >= missed - margin,
          "wrote %d, missed %d, counted %d bytes" % (written, missed, counted))


def run(bclk=12, ws=10, data=9, mclk=13, din=11):
    FAILS.clear()
    # No port named: the driver picks a free one, as CircuitPython's does.
    out = audioutility.I2SOut(bclk, ws, data, main_clock=mclk)
    try:
        out.play(tone(), loop=True)
        seen, fell = watch(out, 3.0)
        check("clean playback: starved() stays 0", max(seen) == 0,
              "max %d" % max(seen))
        check("clean playback: never goes down", not fell)

        seen, fell = watch(out, 1.0, between=gc.collect)
        check("gc.collect() between reads: still 0", max(seen) == 0,
              "max %d" % max(seen))

        # A sample of one second reaches the sink as one write that blocks for
        # that second. The wire is not ahead of audio still being written, so a
        # read in the middle of the write must not count it.
        one_cycle = [int(3000 * math.sin(2 * math.pi * i / 24)) for i in range(24)]
        long_buf = array.array("h", [v for v in one_cycle for _ in (0, 1)] * 1000)
        out.play(audiocore.RawSample(long_buf, sample_rate=RATE,
                                     channel_count=2), loop=True)
        time.sleep_ms(1500)
        first = out.starved()
        seen, fell = watch(out, 2.0)
        check("one-second sample: a read inside a write counts 0",
              first <= 1024 and max(seen) <= 1024,
              "%d, then max %d" % (first, max(seen)))
        # A pause that begins inside that write ends the count when the write
        # returns: nothing is added by the pause itself, and the count holds.
        out.play(audiocore.RawSample(long_buf, sample_rate=RATE,
                                     channel_count=2), loop=True)
        time.sleep_ms(1500)
        out.pause()
        time.sleep(2)
        held = out.starved()
        out.resume()
        time.sleep(2)
        check("pause inside a one-second write: no phantom, count holds",
              held <= 1024 and out.starved() == held,
              "%d -> %d" % (held, out.starved()))
        # A pause and a resume inside one write: nothing phantom is counted.
        out.play(audiocore.RawSample(long_buf, sample_rate=RATE,
                                     channel_count=2), loop=True)
        time.sleep_ms(1300)
        out.pause()
        time.sleep_ms(100)
        out.resume()
        time.sleep(2)
        check("pause and resume inside a write: no phantom",
              out.starved() <= 1024, "%d" % out.starved())
        out.play(tone(), loop=True)

        planted = park_gap(out, "planted 200 ms park: counted")
        seen, fell = watch(out, 1.0, between=gc.collect)
        check("after the park: never goes down", not fell and seen[0] >= planted,
              "%d .. %d" % (seen[0], seen[-1]))
        check("after the park: stops growing", seen[-1] == seen[0],
              "%d -> %d" % (seen[0], seen[-1]))

        held = out.starved()
        out.pause()
        time.sleep_ms(300)
        out.resume()
        time.sleep_ms(300)
        check("a pause is not counted, and the count survives it",
              out.starved() == held, "%d -> %d" % (held, out.starved()))

        out.play(tone(), loop=True)
        time.sleep(1)
        check("play() again starts from 0", out.starved() == 0,
              "%d" % out.starved())

        out.pause()
        time.sleep_ms(150)
        sink = _audioif.i2s_sink_bytes()
        out.resume()
        started = time.ticks_ms()
        while (_audioif.i2s_sink_bytes() == sink
               and time.ticks_diff(time.ticks_ms(), started) < 100):
            pass
        after_resume = "planted 200 ms park just after resume: counted"
        if _audioif.i2s_sink_bytes() == sink:
            check(after_resume, False, "first write after resume did not finish")
        else:
            park_gap(out, after_resume)
        slow_after_resume(out)

        # A recorder on the same channel makes the ring run shallower; the old
        # count read tens to hundreds of bytes here on a clean playback.
        out.stop()
        out.deinit()
        out = audioutility.I2SOut(bclk, ws, data, main_clock=mclk, data_in=din)
        out.play(tone(), loop=True)
        _audioif.rx_open(0, bclk, ws, data, din, RATE, mclk=mclk, ring=20000,
                         take=2)
        buf = bytearray(2000)

        def drain():
            _audioif.rx_read(buf)

        seen, fell = watch(out, 3.0, between=drain)
        check("recording while playing: starved() stays 0", max(seen) == 0,
              "max %d" % max(seen))
        _audioif.rx_close()
    finally:
        out.stop()
        out.deinit()
    print("%d legs failed" % len(FAILS) if FAILS else "all legs passed")
    return not FAILS
