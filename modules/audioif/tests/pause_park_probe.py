# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check that `I2SOut.pause()` reports a pause the pump never reached.

`pause()` asks the pump to park and sets `paused` only when the pump says it
has. When the pump can't park inside the deadline, because it is stuck in a
write the sink won't take, `pause()` raises `RuntimeError("Audio pump did not
park")` and `paused` stays False. This probe makes that happen on the unix
port: the sink is a FIFO one page deep that nobody reads, so the pump blocks
in its write while the pause is asked for.

    python3 tests/pause_park_probe.py <micropython> <scratch-dir>

CPython makes the FIFO and runs this same file under the interpreter named,
which needs audiodsp's usermod and this repository's. The last line is PASS,
or an assertion says what the pause reported. A build whose `pause()` sets
`paused` without the pump's acknowledgement fails with "pause reported
success without a park".
"""

import array
import struct
import sys
import time

_STATUS_PARKED = 7
_ERROR = "Audio pump did not park"


def micropython_probe(fifo):
    import audiocore
    import audioutility

    sample = audiocore.RawSample(array.array("h", [0] * 48000), sample_rate=48000)
    with audioutility.I2SOut(1, 0, 9, sink=fifo) as out:
        out.play(sample, loop=True)
        print("READY")
        assert sys.stdin.readline().strip() == "pause"
        started = time.ticks_ms()
        error = None
        try:
            out.pause()
        except RuntimeError as exc:
            error = str(exc)
        elapsed = time.ticks_diff(time.ticks_ms(), started)
        paused = out.paused
        playing = out.playing
        parked = struct.unpack_from("<Q", out.status, _STATUS_PARKED * 8)[0]
        out.resume()
        print("pause:", elapsed, "ms, error:", repr(error), "paused:", paused,
              "playing:", playing, "pump parked:", parked, "paused after resume:", out.paused)
        assert sys.stdin.readline().strip() == "drain"
    assert elapsed >= 200 and playing and parked == 0
    assert not paused and error == _ERROR, "pause reported success without a park"
    print("PASS: FIFO backpressure rejected the pause")


def host_probe(binary, directory):
    import fcntl
    import os
    from pathlib import Path
    import subprocess
    import tempfile
    import termios

    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        fifo = str(Path(scratch) / "audio.fifo")
        os.mkfifo(fifo)
        fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        try:
            capacity = fcntl.fcntl(fd, fcntl.F_SETPIPE_SZ, os.sysconf("SC_PAGESIZE"))
            # The pump writes 10 ms chunks, and only whole chunks fit in the pipe.
            chunk = 48000 // 100 * 2
            full = capacity // chunk * chunk
            print(binary, "FIFO capacity:", capacity, flush=True)
            with subprocess.Popen(
                [binary, __file__, fifo], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                text=True,
            ) as child:
                assert child.stdout.readline().strip() == "READY"
                waiting = array.array("i", [0])
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    fcntl.ioctl(fd, termios.FIONREAD, waiting)
                    if waiting[0] >= full:
                        break
                    time.sleep(0.005)
                # The block is larger than the pipe. Give the writer time to
                # enter its blocking write before the pause is asked for.
                time.sleep(0.1)
                print("FIFO bytes before pause request:", waiting[0], flush=True)
                child.stdin.write("pause\n")
                child.stdin.flush()
                result = child.stdout.readline().rstrip()
                assert result.startswith("pause:"), result
                print(result, flush=True)
                child.stdin.write("drain\n")
                child.stdin.flush()
                while child.poll() is None:
                    try:
                        os.read(fd, capacity)
                    except BlockingIOError:
                        time.sleep(0.005)
                print(child.stdout.read(), end="")
                assert waiting[0] >= full, "FIFO never filled"
                if child.returncode:
                    raise SystemExit(child.returncode)
        finally:
            os.close(fd)


if sys.implementation.name == "micropython":
    micropython_probe(sys.argv[1])
elif len(sys.argv) != 3:
    raise SystemExit("usage: python3 pause_park_probe.py <micropython> <scratch-dir>")
else:
    host_probe(*sys.argv[1:])
