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


def other_core(step, results):
    results[step] = os.listdir("/ram")


def second_thread_can_use_it(step):
    results = {}
    _thread.start_new_thread(other_core, (step, results))
    for _ in range(500):
        if step in results:
            return True
        time.sleep_ms(10)
    return False


bdev = RAMBlockDevice(256)
vfs.VfsFat.mkfs(bdev)
bad = []
for step, readonly in (("read-only mount", True), ("read-write mount", False)):
    os.mount(vfs.VfsFat(bdev), "/ram", readonly=readonly)
    try:
        if not second_thread_can_use_it(step):
            bad.append(step)
            break
    finally:
        os.umount("/ram")
print("FAIL, stalled after the" if bad else "PASS", *bad)
