# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# micropython.mem_info(1) printing to a littlefs file while the other core uses
# the filesystem, on an rp2 board:
#
#     mcuctl run --follow --timeout 600 tests/rp2/mem_info_to_file.py
#
# The print goes to a file through os.dupterm, and the other core lists a
# directory in a loop. It ends with PASS. On a Pimoroni Pico Plus 2 W (8 MB PSRAM
# heap) the 200 dumps measured about 20.7 MB and 47 minutes: each dump grows as
# the dumps fragment the heap (60 dumps came to 1.5 MB in under 4 minutes).
# The output streams the whole time, so the runner's --timeout, which limits how
# long the script may print nothing, can stay short. A build where
# the two wait on each other hangs without printing it. It prints FAIL if the
# file sink stops taking the output (os.dupterm drops a sink whose write
# raises) or if the other core listed nothing while the dumps ran.
import io
import _thread
import micropython
import os
import time
import vfs

DUMPS = 200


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


class FileTerm(io.IOBase):
    def __init__(self, f):
        self.f = f
        self.written = 0

    def readinto(self, buf):
        return None

    def write(self, data):
        self.f.write(data)
        self.written += len(data)
        # Rewind often, so the small disk never fills.
        if self.f.tell() > 16384:
            self.f.seek(0)
        return len(data)


bdev = RAMBlockDevice(256)
vfs.VfsLfs2.mkfs(bdev)
fs = vfs.VfsLfs2(bdev)
fs.mkdir("d")
log = fs.open("log", "wb")
term = FileTerm(log)
stop = [False]
lists = [0]
lister_done = [False]


def lister():
    while not stop[0]:
        list(fs.ilistdir("/"))
        fs.getcwd()
        lists[0] += 1
    lister_done[0] = True


_thread.start_new_thread(lister, ())
while not lists[0]:
    time.sleep_ms(1)
os.dupterm(term)
before = lists[0]
for _ in range(DUMPS):
    micropython.mem_info(1)
during = lists[0] - before
kept = os.dupterm(None)
stop[0] = True
# rp2 has one extra thread, the lister: wait for its last statement before the
# log closes.
for _ in range(1000):
    if lister_done[0]:
        break
    time.sleep_ms(10)
else:
    print("FAIL: the lister never finished")
    raise SystemExit
log.close()
print("bytes to the file", term.written, "directory listings during the dumps", during)
print("PASS" if kept is term and term.written and during else "FAIL")
