# SPDX-FileCopyrightText: 2027 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check that a full Unix FIFO releases the pump and its held sample.

Run with `python3 fifo_timeout_probe.py <micropython> <scratch-dir>`.
The host fills a FIFO and holds it open without reading. The pump must report
a timed-out write without adding bytes, and RawSample.deinit() must return
while the FIFO is still full.
"""

import sys
import time


def micropython_probe(fifo):
    import array
    import struct

    import audiocore
    import audiopump

    assert audiopump.driver() == "pthread"
    timeout_ms = 80
    allowance_ms = 500
    status = bytearray(audiopump.STATUS_BYTES)
    sample = audiocore.RawSample(array.array("h", [0] * 4800), sample_rate=48000)
    started = time.ticks_ms()
    audiopump.spawn(sample, 0x7FFFFFFF, status, sink=fifo, loop=True, timeout_ms=timeout_ms)
    timeouts = written = 0
    while time.ticks_diff(time.ticks_ms(), started) < allowance_ms:
        timeouts, written = struct.unpack_from("<QQ", status, 14 * 8)
        if timeouts:
            break
        time.sleep_ms(1)
    elapsed = time.ticks_diff(time.ticks_ms(), started)
    print("FIFO write:", elapsed, "ms, timeouts:", timeouts, "bytes written:", written)
    print("Calling RawSample.deinit() with the FIFO still full")
    started = time.ticks_ms()
    sample.deinit()
    deinit_ms = time.ticks_diff(time.ticks_ms(), started)
    print("RawSample.deinit():", deinit_ms, "ms")
    audiopump.shutdown()
    assert timeouts and written == 0, "full FIFO write did not report a timeout"
    assert timeout_ms <= elapsed < allowance_ms, elapsed
    assert deinit_ms < allowance_ms, deinit_ms
    print("PASS: the full FIFO released the write and the sample")


def host_probe(binary, directory):
    import os
    from pathlib import Path
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        fifo = Path(scratch) / "audio.fifo"
        os.mkfifo(fifo)
        fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        try:
            # Fill the pipe a page at a time so the first pump write must wait.
            page = bytes(os.sysconf("SC_PAGESIZE"))
            while True:
                try:
                    os.write(fd, page)
                except BlockingIOError:
                    break
            subprocess.run([binary, __file__, fifo], check=True, timeout=5)
        finally:
            os.close(fd)


if sys.implementation.name == "micropython":
    micropython_probe(sys.argv[1])
else:
    host_probe(*sys.argv[1:])
