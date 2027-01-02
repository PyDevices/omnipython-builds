# SPDX-FileCopyrightText: 2027 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check that a slow FIFO reader gets every byte the pump writes.

Run with `python3 fifo_slow_reader_probe.py <micropython> <scratch-dir>`.
The host shrinks a FIFO to one page and drains it slower than real time.
Each pump block is 7,680 bytes (10 ms of 192 kHz stereo), larger than the
pipe, so a sink that gives up after one partial write loses the block's tail.
The reader must receive every block whole, with no timeout reported.
"""

import sys

BLOCKS = 4
FRAMES = 1920


def pattern():
    import array

    return array.array("h", [(i * 7) % 30000 - 15000 for i in range(FRAMES * 2)])


def micropython_probe(fifo):
    import struct

    import audiocore
    import audiopump

    assert audiopump.driver() == "pthread"
    status = bytearray(audiopump.STATUS_BYTES)
    sample = audiocore.RawSample(pattern(), channel_count=2, sample_rate=192000)
    audiopump.spawn(sample, BLOCKS, status, sink=fifo, loop=True, timeout_ms=2000)
    assert audiopump.join(10000), "the pump did not finish"
    timeouts, written = struct.unpack_from("<QQ", status, 14 * 8)
    audiopump.shutdown()
    print("timeouts:", timeouts, "bytes written:", written)


def host_probe(binary, directory):
    import fcntl
    import os
    from pathlib import Path
    import subprocess
    import tempfile
    import threading
    import time

    want = bytes(pattern()) * BLOCKS
    got = bytearray()
    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        fifo = Path(scratch) / "audio.fifo"
        os.mkfifo(fifo)
        fd = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
        fcntl.fcntl(fd, 1031, os.sysconf("SC_PAGESIZE"))  # F_SETPIPE_SZ
        done = threading.Event()

        def drain():
            # 512 bytes every 2 ms is a third of real time at 192 kHz stereo.
            while True:
                try:
                    chunk = os.read(fd, 512)
                except BlockingIOError:
                    chunk = None
                if chunk:
                    got.extend(chunk)
                elif done.is_set() and chunk is not None:
                    return
                time.sleep(0.002)

        reader = threading.Thread(target=drain)
        reader.start()
        try:
            run = subprocess.run([binary, __file__, fifo], capture_output=True,
                                 text=True, timeout=15)
        finally:
            done.set()
            reader.join(5)
            os.close(fd)
    print(run.stdout.strip())
    if run.returncode:
        print(run.stderr.strip())
        sys.exit("FAIL: the pump exited with %d" % run.returncode)
    fields = run.stdout.split()
    timeouts, written = int(fields[1]), int(fields[4])
    print("reader received", len(got), "of", len(want), "bytes")
    if timeouts or written != len(want) or bytes(got) != want:
        sys.exit("FAIL: the slow reader did not get every block whole")
    print("PASS: every byte reached the slow reader")


if sys.implementation.name == "micropython":
    micropython_probe(sys.argv[1])
else:
    host_probe(*sys.argv[1:])
