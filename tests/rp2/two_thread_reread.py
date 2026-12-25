# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Two threads re-reading two different files, on an rp2 board:
#
#     mcuctl run tests/rp2/two_thread_reread.py
#
# Core 1 reads one file and this thread another, 2000 times each, and compares
# every read with its first. It does that on the board's littlefs, and on a FAT filesystem (vfs.VfsFat)
# that lives on a block device in RAM, which stands in for an SD card. It prints
# the mismatches, OSErrors and overlaps inside the block device for each, then PASS or FAIL. It uses just
# the one extra thread rp2 has. A build without the
# filesystem lock fails within seconds, with OSErrors, wrong data or a hard fault
# that drops the connection.
import _thread
import os
import time
import vfs

READS = 2000
TIMEOUT_S = 900
stuck = []
DIR = "two_thread_reread"


def body(tag, size):
    return bytes(tag + i % 23 for i in range(size))


DATA = (body(65, 7100), body(97, 5700))


class RAMBlockDevice:
    # The filesystem lock lets one thread at a time into the block device, so
    # two threads inside it at once are counted as overlaps.
    def __init__(self, blocks):
        self.data = bytearray(blocks * 512)
        self.inside = 0
        self.overlaps = 0

    def enter(self):
        self.inside += 1
        if self.inside > 1:
            self.overlaps += 1
        for _ in range(30):  # time for another thread to arrive
            pass

    def leave(self):
        self.inside -= 1

    def readblocks(self, block, buf, offset=0):
        self.enter()
        addr = block * 512 + offset
        buf[:] = memoryview(self.data)[addr : addr + len(buf)]
        self.leave()

    def writeblocks(self, block, buf, offset=None):
        self.enter()
        if offset is None:
            offset = 0
        addr = block * 512 + offset
        self.data[addr : addr + len(buf)] = buf
        self.leave()

    def ioctl(self, op, arg):
        self.enter()
        self.leave()
        if op == 4:  # block count
            return len(self.data) // 512
        if op == 5:  # block size
            return 512
        return 0


def start(fn, args):
    # rp2 runs one extra thread, on core 1. It frees the core a moment after the
    # thread's last statement, so a start right after one can need a retry.
    for _ in range(100):
        try:
            _thread.start_new_thread(fn, args)
            return
        except OSError:
            time.sleep_ms(10)
    raise OSError("core 1 stayed in use")


def reader(opener, path, result, done, label=None, extra=None):
    first = None
    mismatches = errors = 0
    for n in range(READS):
        if label and n % (READS // 10) == 0:
            # mcuctl run shows nothing until a script ends, so say how far it is.
            print(label, n * 100 // READS, "%")
        try:
            with opener(path, "rb") as f:
                got = f.read()
        except OSError:
            errors += 1
            continue
        if first is None:
            first = got
        elif got != first:
            mismatches += 1
        if extra:
            extra()
    result[:] = [mismatches, errors]
    done[0] = True


def run(name, opener, prefix, sync=False, overlaps=lambda: 0):
    paths = [prefix + "a", prefix + "b"]
    for path, data in zip(paths, DATA):
        with opener(path, "wb") as f:
            f.write(data)
    results = [[0, 0], [0, 0]]
    done = [False]
    t0 = time.ticks_ms()
    # Core 1 reads one file. This thread reads the other and, with sync, calls
    # os.sync() after every read.
    start(reader, (opener, paths[1], results[1], done))
    reader(opener, paths[0], results[0], [False], name, os.sync if sync else None)
    for _ in range(TIMEOUT_S * 100):
        if done[0]:
            break
        time.sleep_ms(10)
    else:
        # The thread on core 1 is still reading: leave everything as it is.
        print(name, "FAIL: the thread on core 1 never finished")
        stuck.append(name)
        return 1
    # Each thread's file also has to hold what was written.
    wrong = 0
    for path, data in zip(paths, DATA):
        with opener(path, "rb") as f:
            if f.read() != data:
                wrong += 1
    mismatches = results[0][0] + results[1][0] + wrong
    errors = results[0][1] + results[1][1]
    errors += overlaps()
    print(name, "mismatches", mismatches, "OSErrors and overlaps", errors, "in", time.ticks_diff(time.ticks_ms(), t0), "ms")
    return mismatches + errors


bad = 0

# The board's own filesystem, littlefs on its flash.
try:
    os.mkdir(DIR)
except OSError:
    pass
try:
    bad += run("littlefs", open, DIR + "/")
finally:
    if not stuck:
        for name in os.listdir(DIR):
            os.remove(DIR + "/" + name)
        os.rmdir(DIR)

# FAT on a RAM block device, mounted so os.sync() reaches it. This thread calls
# os.sync() after each read while core 1 reads.
if not stuck:
    bdev = RAMBlockDevice(256)
    vfs.VfsFat.mkfs(bdev)
    os.mount(vfs.VfsFat(bdev), "/ram")
    bdev.overlaps = 0
    try:
        bad += run("FAT on RAM, with os.sync()", open, "/ram/", True, lambda: bdev.overlaps)
    finally:
        if not stuck:
            os.umount("/ram")

print("FAIL" if bad else "PASS", bad, "faults")
