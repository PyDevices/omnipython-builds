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
`run_join_timeout()` and `run_deinit_timeout()` also test firmware that
writes whole samples to I2S.
`run_stop_slow_park()` holds the pump's task after its loop ends with
`_audioif.task_exit_delay()`, so `stop()` releases it in that gap.

A soft reset under a writer that is still writing takes two calls with a
Ctrl-D between them, typed at the REPL while the writer still writes:

    >>> import p4_starved_probe as p; p.arm_soft_reset()
    (Ctrl-D)
    >>> import p4_starved_probe as p; p.after_soft_reset()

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


def slow_mixer(voices=48):
    # Render 128 frames per pull, with enough voices to miss DMA deadlines.
    # Compare the sink and wire clocks to prove the load actually ran slow.
    mixer = audiomixer.Mixer(voice_count=voices, buffer_size=1024,
                            sample_rate=RATE, channel_count=2)
    notes = tuple(range(48, 60))
    for voice in mixer.voice:
        synth = synthio.Synthesizer(sample_rate=RATE, channel_count=2)
        synth.press(notes)
        voice.play(synth)
        voice.level = 1 / voices
    return mixer


def slow_after_resume(out):
    mixer = slow_mixer()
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


def short_hole_after_resume(out, sample):
    # A slow first pull gives us a chance to park before much audio queues.
    # At RATE the default ring is six descriptors of 128 frames.
    out.play(slow_mixer(24))
    time.sleep_ms(100)
    out.pause()
    time.sleep_ms(100)
    held = out.starved()
    sink = _audioif.i2s_sink_bytes()
    wire = _audioif.i2s_dma_bytes()
    start = time.ticks_ms()
    out.resume()
    time.sleep_us(1000)
    parked = audiopump.park(26000)
    parked_at = _audioif.i2s_dma_bytes() - wire
    written = _audioif.i2s_sink_bytes() - sink
    out.retarget(sample, loop=True)
    desc = 128 * FRAME
    while (_audioif.i2s_dma_bytes() - wire < 5 * desc
           and time.ticks_diff(time.ticks_ms(), start) < 40):
        pass
    parked_wire = _audioif.i2s_dma_bytes() - wire
    audiopump.unpark()
    while (_audioif.i2s_sink_bytes() - sink == written
           and time.ticks_diff(time.ticks_ms(), start) < 40):
        pass
    restarted_wire = _audioif.i2s_dma_bytes() - wire
    time.sleep_ms(80)
    counted = out.starved() - held
    lap = 6 * desc
    check("short hole within the first lap after resume: counted",
          parked and written >= desc and parked_wire - parked_at >= written + desc
          and parked_wire <= restarted_wire < lap and desc <= counted < lap,
          "wrote %d, parked at %d, restarted at %d/%d wire bytes, counted %d"
          % (written, parked_at, restarted_wire, lap, counted))


def pause_at_hole(out, sample):
    out.play(sample, loop=True)
    time.sleep_ms(100)
    holes = []
    extra = []
    parked = True
    for _ in range(8):
        before = out.starved()
        parked = audiopump.park(200000) and parked
        time.sleep_ms(100)
        growing = out.starved()
        audiopump.unpark()
        out.pause()
        time.sleep_ms(60)
        out.resume()
        time.sleep_ms(80)
        holes.append(growing - before)
        extra.append(out.starved() - growing)
    # The writer and pause can reach the hole at the same time. Leave room
    # for a few more descriptors between the last read and the handoff.
    check("pause as the writer ends a hole: counted once",
          parked and min(holes) >= RATE * FRAME * 50 // 1000
          and min(extra) >= 0 and max(extra) <= RATE * FRAME * 25 // 1000,
          "holes %d .. %d bytes, at most %d added" % (min(holes), max(holes), max(extra)))


def pause_at_start(out, sample):
    after_play = []
    after_resume = []
    for delay in (0, 30, 100, 300, 1000, 3000):
        out.play(sample, loop=True)
        time.sleep_us(delay)
        out.pause()
        time.sleep_ms(60)
        after_play.append(out.starved())
        out.resume()
        time.sleep_us(delay)
        out.pause()
        time.sleep_ms(60)
        out.resume()
        time.sleep_ms(80)
        after_resume.append(out.starved())
    check("pauses around the first writes: starved() stays 0",
          max(after_play) == 0 and max(after_resume) == 0,
          "max %d after play, %d across resumes" % (max(after_play), max(after_resume)))


def run_join_timeout(bclk=12, ws=10, data=9, mclk=13, retune=False):
    FAILS.clear()
    out = audioutility.I2SOut(bclk, ws, data, main_clock=mclk)
    try:
        sample = tone()
        out.play(sample, loop=True)
        time.sleep_ms(100)
        primed = park_gap(out, "prime the old performance with a real gap")
        # Leave another gap for the long write to book when it returns.
        samples = array.array("h", bytes(7 * RATE * FRAME))
        parked = audiopump.park(200000)
        out.retarget(audiocore.RawSample(samples, sample_rate=RATE, channel_count=2),
                     loop=True)
        time.sleep_ms(100)
        audiopump.unpark()
        time.sleep_ms(150)
        out.pause()
        held = out.starved()
        state = _audioif.i2s_state()
        wire = _audioif.i2s_dma_bytes()
        next_rate = 2 * RATE if retune else RATE
        next_sample = tone(rate=next_rate) if retune else sample
        start = time.ticks_ms()
        refused = False
        try:
            out.play(next_sample, loop=True)
        except ValueError as exc:
            if "already spawned" not in str(exc):
                raise
            refused = True
        elapsed = time.ticks_diff(time.ticks_ms(), start)
        failed_play = out.starved()
        after_state = _audioif.i2s_state()
        check("timed-out play leaves the I2S channel running",
              elapsed >= 4900 and refused and state == after_state
              and _audioif.i2s_dma_bytes() > wire,
              "%d ms, %s -> %s, retune=%s"
              % (elapsed, state, after_state, retune))

        # Observe the thread finish without releasing its slot ourselves.
        deadline = time.ticks_add(time.ticks_ms(), 4000)
        while audiopump.running() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
            time.sleep_ms(10)
        finished = not audiopump.running()
        after_writer = out.starved()
        new_gap = after_writer - held
        check("timed-out play preserves the gap from the last write",
              parked and finished and held >= primed > 0 and held == failed_play
              and RATE * FRAME * 50 // 1000 <= new_gap <= RATE * FRAME * 150 // 1000,
              "%d -> %d -> %d, retune=%s" % (held, failed_play, after_writer, retune))

        restarted = False
        if finished:
            try:
                out.play(next_sample, loop=True)
            except ValueError as exc:
                if "already spawned" not in str(exc):
                    raise
            else:
                restarted = out.playing
        rate = _audioif.i2s_state()[0]
        reset = out.starved()
        check("play retries after the old writer finishes without join()",
              restarted and rate == next_rate and reset == 0,
              "restarted=%s at %d Hz, %d -> %d" % (restarted, rate, after_writer, reset))
    finally:
        out.stop()
        audiopump.join(4000)
        out.deinit()
    return not FAILS


def run_deinit_timeout(bclk=12, ws=10, data=9, mclk=13, reopen=False):
    # deinit() keeps the channel while a writer it could not join still
    # writes. A later deinit(), or the next output when `reopen`, closes it.
    FAILS.clear()
    out = audioutility.I2SOut(bclk, ws, data, main_clock=mclk)
    nxt = None
    try:
        out.play(tone(), loop=True)
        time.sleep_ms(100)
        # One write of 7 s of silence outlasts the 5 s join in deinit().
        samples = array.array("h", bytes(7 * RATE * FRAME))
        parked = audiopump.park(200000)
        out.retarget(audiocore.RawSample(samples, sample_rate=RATE, channel_count=2),
                     loop=True)
        time.sleep_ms(100)
        audiopump.unpark()
        time.sleep_ms(150)
        start = time.ticks_ms()
        out.deinit()
        elapsed = time.ticks_diff(time.ticks_ms(), start)
        state = _audioif.i2s_state()
        wire = _audioif.i2s_dma_bytes()
        time.sleep_ms(50)
        check("timed-out deinit leaves the channel to the writer",
              parked and elapsed >= 4900 and state is not None
              and audiopump.running() and _audioif.i2s_dma_bytes() > wire,
              "%d ms, state %s" % (elapsed, state))

        try:
            nxt = audioutility.I2SOut(bclk, ws, data, main_clock=mclk)
        except RuntimeError:
            busy = True
        else:
            busy = False
        check("a new output waits for that writer", busy and audiopump.running())

        deadline = time.ticks_add(time.ticks_ms(), 4000)
        while audiopump.running() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
            time.sleep_ms(10)
        finished = not audiopump.running()
        left = _audioif.i2s_state()
        if reopen:
            if nxt is None:
                nxt = audioutility.I2SOut(bclk, ws, data, main_clock=mclk)
            try:
                nxt.play(tone(), loop=True)
            except ValueError as exc:
                refused = str(exc)
            else:
                refused = ""
            time.sleep_ms(100)
            # What the writer handed the driver: the DMA's own count also
            # grows while it clocks out zeros for an output that never wrote.
            sink = _audioif.i2s_sink_bytes()
            time.sleep_ms(50)
            check("the next output takes the channel once it is done",
                  finished and left is not None and not refused and nxt.playing
                  and _audioif.i2s_sink_bytes() > sink,
                  "state %s -> %s %s" % (left, _audioif.i2s_state(), refused))
            nxt.deinit()
        else:
            out.deinit()
        check("the channel closes after the writer finishes",
              finished and left is not None and _audioif.i2s_state() is None,
              "state %s -> %s" % (left, _audioif.i2s_state()))
    finally:
        audiopump.join(8000)
        out.deinit()
        if nxt is not None:
            nxt.deinit()
    return not FAILS


def run_stop_slow_park(bclk=12, ws=10, data=9, mclk=13, delay_ms=100):
    # stop() joins the pump's loop and then releases its task. A task still
    # short of parking then, as one preempted there would be, must not cost
    # the output its channel: the next play() has to write.
    FAILS.clear()
    out = audioutility.I2SOut(bclk, ws, data, main_clock=mclk)
    try:
        out.play(tone(), loop=True)
        time.sleep_ms(100)
        _audioif.task_exit_delay(delay_ms)
        try:
            out.stop()
        finally:
            _audioif.task_exit_delay(0)
        out.play(tone(), loop=True)
        time.sleep_ms(100)
        sink = _audioif.i2s_sink_bytes()
        time.sleep_ms(200)
        written = _audioif.i2s_sink_bytes() - sink
        check("play() writes after a stop() whose task parked late",
              out.playing and written > 0, "%d bytes written" % written)
    finally:
        out.deinit()
    return not FAILS


_KEPT = []


def arm_soft_reset(bclk=12, ws=10, data=9, mclk=13, deinit=True, seconds=10,
                   fade=False):
    # Leave a writer inside one long write and return, for a soft reset to
    # land while it still writes. With `deinit`, deinit()'s join has timed
    # out first, so the output is finished but still owns the channel. With
    # `fade`, the long block fades in, which the pump writes as many short
    # writes with no stop check between them.
    FAILS.clear()
    out = audioutility.I2SOut(bclk, ws, data, main_clock=mclk)
    _KEPT.append(out)
    out.play(tone(), loop=True)
    time.sleep_ms(100)
    samples = array.array("h", bytes(int(seconds * RATE) * FRAME))
    sample = audiocore.RawSample(samples, sample_rate=RATE, channel_count=2)
    _KEPT.append(sample)
    if fade:
        fades = audiopump.fades()
        parked = audiopump.retarget(sample, loop=True, fade=True,
                                    timeout_us=500000)
        time.sleep_ms(250)
        parked = parked and audiopump.fades() > fades
    else:
        parked = audiopump.park(200000)
        out.retarget(sample, loop=True)
        time.sleep_ms(100)
        audiopump.unpark()
        time.sleep_ms(150)
    elapsed = 0
    if deinit:
        start = time.ticks_ms()
        out.deinit()
        elapsed = time.ticks_diff(time.ticks_ms(), start)
    check("a writer is still writing for the soft reset",
          parked and audiopump.running() and _audioif.i2s_state() is not None
          and (elapsed >= 4900 if deinit else out.playing),
          "deinit=%s fade=%s took %d ms" % (deinit, fade, elapsed))
    return not FAILS


def after_soft_reset(bclk=12, ws=10, data=9, mclk=13, scrub_kb=4096):
    # Run first after the soft reset that ended `arm_soft_reset()`. Zeroed
    # blocks kept over the heap first make a freed output read as a live one,
    # so an owner left behind by the reset refuses the new output.
    FAILS.clear()
    scrub = []
    try:
        for _ in range(scrub_kb // 16):
            scrub.append(bytearray(16384))
    except MemoryError:
        pass
    check("the soft reset closed the channel and the writer",
          _audioif.i2s_state() is None and not audiopump.running(),
          "state %s, scrubbed %d kB" % (_audioif.i2s_state(), 16 * len(scrub)))
    out = None
    try:
        try:
            out = audioutility.I2SOut(bclk, ws, data, main_clock=mclk)
        except RuntimeError as exc:
            check("a new output after the soft reset", False, str(exc))
            return False
        out.play(tone(), loop=True)
        time.sleep_ms(100)
        sink = _audioif.i2s_sink_bytes()
        time.sleep_ms(200)
        written = _audioif.i2s_sink_bytes() - sink
        check("a new output plays after the soft reset",
              out.playing and written > 0, "%d bytes written" % written)
        # stop() releases the pump's task, which must leave this output's
        # channel enabled for the next play().
        out.stop()
        out.play(tone(), loop=True)
        time.sleep_ms(100)
        sink = _audioif.i2s_sink_bytes()
        time.sleep_ms(200)
        written = _audioif.i2s_sink_bytes() - sink
        check("and plays again after a stop()",
              out.playing and written > 0, "%d bytes written" % written)
        out.deinit()
        check("and its deinit() closes the channel",
              _audioif.i2s_state() is None, "state %s" % (_audioif.i2s_state(),))
    finally:
        if out is not None:
            out.deinit()
    return not FAILS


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
        long_sample = audiocore.RawSample(long_buf, sample_rate=RATE, channel_count=2)
        out.play(long_sample, loop=True)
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

        out.play(long_sample, loop=True)
        sink = _audioif.i2s_sink_bytes()
        wire = _audioif.i2s_dma_bytes()
        time.sleep_ms(50)
        start = time.ticks_ms()
        out.pause()
        elapsed = time.ticks_diff(time.ticks_ms(), start)
        first_still_writing = _audioif.i2s_sink_bytes() == sink and _audioif.i2s_dma_bytes() > wire
        out.resume()
        # Park again at the old write's boundary. There is still no audio
        # from the resumed performance, so this silence is before its anchor.
        parked = audiopump.park(1500000)
        out.retarget(tone(), loop=True)
        time.sleep_ms(100)
        counted = out.starved()
        audiopump.unpark()
        time.sleep_ms(200)
        check("resume before the first write returns: no phantom",
              elapsed >= 100 and first_still_writing and parked and counted == 0,
              "pause took %d ms, first write blocked=%s, %d bytes"
              % (elapsed, first_still_writing, counted))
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
        short_hole_after_resume(out, tone())
        pause_at_start(out, tone())
        pause_at_hole(out, tone())

        held = out.starved()
        out.stop()
        stopped = out.starved()
        wire = _audioif.i2s_dma_bytes()
        time.sleep_ms(300)
        out.stop()
        after_stop = out.starved()
        check("stop() freezes the count while the wire runs",
              held == stopped == after_stop and _audioif.i2s_dma_bytes() > wire,
              "%d -> %d -> %d" % (held, stopped, after_stop))

        # Reuse the same channel after the idle wire has filled the driver's
        # queue of free buffers. The first writes are smaller than a descriptor.
        out.play(tone(), loop=True)
        seen, _ = watch(out, 0.5)
        check("replay after idle stop: starved() stays 0",
              audiopump.running() and max(seen) == 0, "max %d" % max(seen))

        out.play(tone())
        time.sleep_ms(100)
        finished = not audiopump.running()
        wire = _audioif.i2s_dma_bytes()
        first = out.starved()
        time.sleep_ms(300)
        idle = out.starved()
        playing = out.playing
        reaped = out.starved()
        check("one-shot end: starved() stays 0 before playing read",
              finished and not playing and _audioif.i2s_dma_bytes() > wire
              and first == idle == reaped == 0,
              "%d -> %d -> %d, pump finished=%s" % (first, idle, reaped, finished))

        # A recorder on the same channel makes the ring run shallower; the old
        # count read tens to hundreds of bytes here on a clean playback.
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
