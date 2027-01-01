# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check that `starved()` on an Arduino GIGA R1's DAC counts real underruns
and nothing else.

    mcuctl put -d COM5 tests/giga_starved_probe.py /flash/giga_starved_probe.py
    mcuctl exec -d COM5 "import giga_starved_probe as p; p.run()"

A finished one-shot leaves the DAC clocking silence until the next `play()`.
That silence is idle, not starvation, so `starved()` must hold still after
`playing` goes False. The probe also plants real underruns: it switches the
render to the interpreter and blocks it with `time.sleep_us()`, so the DAC
runs past what was written, and checks they are counted and kept.

Every leg prints PASS or FAIL and the last line is the tally.
"""

import array
import math
import time

import _audioif
import audiocore
import audioutility
import pyb

RATE = 22050
FAILS = []


def check(name, ok, detail=""):
    print("%-52s %s %s" % (name, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILS.append(name)


def tone(ms):
    n = RATE * ms // 1000
    return array.array("h", [int(12000 * math.sin(2 * math.pi * i / 40)) for i in range(n)])


def wait_done(out, ms=5000):
    t0 = time.ticks_ms()
    while out.playing and time.ticks_diff(time.ticks_ms(), t0) < ms:
        time.sleep_ms(5)
    return not out.playing


def readings(out, n=6, gap_ms=500):
    seen = []
    for _ in range(n):
        time.sleep_ms(gap_ms)
        seen.append(out.starved())
    return seen


def one_shot(out):
    # A short one-shot, polled to the end, then several reads over 3 s.
    out.play(audiocore.RawSample(tone(200), sample_rate=RATE))
    check("one-shot: playing goes False", wait_done(out))
    at_end = out.starved()
    seen = readings(out)
    print("  starved after the end:", at_end, seen)
    check("one-shot: starved() holds after the end", all(s == at_end for s in seen),
          "%d -> %d" % (at_end, seen[-1]))
    check("one-shot: a clean one-shot starves nothing", at_end == 0, "%d" % at_end)


def planted_loop(out):
    # A loop on the interpreter, blocked for 300 ms: the DAC plays past the
    # written audio, and that is real starvation.
    out.play(audiocore.RawSample(tone(100), sample_rate=RATE), loop=True)
    time.sleep_ms(300)
    before = out.starved()
    time.sleep_us(300000)
    out.playing
    time.sleep_ms(100)
    after = out.starved()
    print("  starved around the planted gap:", before, after)
    check("planted loop: clean before the gap", before == 0, "%d" % before)
    check("planted loop: the gap is counted", after > 0, "%d bytes" % after)
    out.stop()
    seen = readings(out, 4)
    check("planted loop: held after stop()", all(s == after for s in seen),
          "%d -> %d" % (after, seen[-1]))


def planted_one_shot(out):
    # A one-second one-shot with the same gap in the middle: the count keeps
    # what was starved, and doesn't grow once the sample has ended.
    out.play(audiocore.RawSample(tone(1000), sample_rate=RATE))
    time.sleep_ms(300)
    time.sleep_us(300000)
    check("planted one-shot: playing goes False", wait_done(out))
    at_end = out.starved()
    seen = readings(out)
    print("  starved after the end:", at_end, seen)
    check("planted one-shot: the gap is counted", at_end > 0, "%d bytes" % at_end)
    check("planted one-shot: holds after the end", all(s == at_end for s in seen),
          "%d -> %d" % (at_end, seen[-1]))


def clean_loop(out):
    # On the render interrupt the same block of the interpreter starves nothing.
    out.play(audiocore.RawSample(tone(100), sample_rate=RATE), loop=True)
    time.sleep_ms(300)
    time.sleep_us(300000)
    out.playing
    time.sleep_ms(300)
    n = out.starved()
    out.stop()
    check("irq loop: a blocked interpreter starves nothing", n == 0, "%d" % n)


def run():
    out = audioutility.AudioOut(pyb.Pin("PA5"), right_channel=pyb.Pin("PA4"))
    mode = _audioif.render_mode()
    try:
        _audioif.render_mode("irq")
        one_shot(out)
        clean_loop(out)
        _audioif.render_mode("interpreter")
        one_shot(out)
        planted_loop(out)
        planted_one_shot(out)
    finally:
        _audioif.render_mode(mode)
        out.deinit()
    print("%d failed" % len(FAILS) if FAILS else "all passed")
