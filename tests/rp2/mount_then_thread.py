# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# A FAT filesystem mounted read-only and then read-write, and a second thread
# using it, on an rp2 board:
#
#     mcuctl run tests/rp2/mount_then_thread.py
#
# Mounting takes the filesystem lock. If a mount left it held, the other core's
# first filesystem call would wait for ever, so each step gives the second
# thread five seconds. It prints PASS, or FAIL and the step that stalled.
import _thread
import os
import time
import vfs


class RAMBlockDevice:
    def __init__(self, blocks):
        self.data = bytearray(blocks * 512)

    def readblocks(self, block, buf, offset=0):
        addr = block * 512 + offset
        buf[:] = memoryview(self.data)[addr : addr + len(buf)]

    def writeblocks(self, block, buf, offset=None):
        addr = block * 512 + (offset or 0)
        self.data[addr : addr + len(buf)] = buf

    def ioctl(self, op, arg):
        return {4: len(self.data) // 512, 5: 512}.get(op, 0)


def other_core(results, done):
    results.append(os.listdir("/ram"))
    done[0] = True


def start(fn, args):
    # rp2 runs one extra thread, on core 1, and frees the core a moment after
    # the thread's last statement, so a start right after one can need a retry.
    for _ in range(100):
        try:
            _thread.start_new_thread(fn, args)
            return
        except OSError:
            time.sleep_ms(10)
    raise OSError("core 1 stayed in use")


def second_thread_can_use_it():
    results = []
    done = [False]
    start(other_core, (results, done))
    for _ in range(500):
        if done[0]:
            return True
        time.sleep_ms(10)
    return False


bdev = RAMBlockDevice(256)
vfs.VfsFat.mkfs(bdev)
bad = []
for step, readonly in (("read-only mount", True), ("read-write mount", False)):
    os.mount(vfs.VfsFat(bdev), "/ram", readonly=readonly)
    if not second_thread_can_use_it():
        # The thread is still waiting: leave the filesystem mounted under it.
        bad.append(step)
        break
    os.umount("/ram")
print("FAIL, stalled after the" if bad else "PASS", *bad)
