# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Interrupting micropython.mem_info(1) must release the GC and filesystem locks
# so core 1 can still allocate and use littlefs, on an rp2 board:
#
#     mcuctl run --follow --timeout 60 tests/rp2/mem_info_interrupt_releases_gc.py
#
# An os.dupterm sink waits for the "GC memory layout" header, which
# gc_dump_alloc_table() prints once it holds both locks, then schedules a
# keyboard interrupt and detaches itself. The interrupt lands while USB CDC
# output is still inside the dump. A build that skips GC_EXIT() or
# VFS_EXIT() on the exception leaves core 1 blocked forever and prints FAIL.
import io
import _thread
import micropython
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


class InterruptTerm(io.IOBase):
    def __init__(self):
        self.fired = False
        self.tail = b""

    def readinto(self, buf):
        return None

    def write(self, data):
        n = len(data)
        if self.fired:
            return n
        # The header can arrive split across writes, so keep a short tail.
        seen = self.tail + bytes(data)
        self.tail = seen[-16:]
        if b"memory layout" in seen:
            self.fired = True
            os.dupterm(None)
            micropython.schedule(micropython.kbd_intr, None)
        return n


def start(fn, args):
    for _ in range(100):
        try:
            _thread.start_new_thread(fn, args)
            return
        except OSError:
            time.sleep_ms(10)
    raise OSError("core 1 stayed in use")


def check_core1(fs):
    state = [False, False, False]  # alloc_ok, vfs_ok, done

    def worker():
        bufs = [bytearray(64) for _ in range(32)]
        if len(bufs) == 32:
            state[0] = True
        list(fs.ilistdir("/"))
        state[1] = True
        state[2] = True

    start(worker, ())
    for _ in range(500):
        if state[2]:
            return state
        time.sleep_ms(10)
    return state


bdev = RAMBlockDevice(128)
vfs.VfsLfs2.mkfs(bdev)
fs = vfs.VfsLfs2(bdev)
fs.mkdir("d")

# Scatter small allocations so mem_info(1) produces plenty of output.
keep = [bytearray(32) for _ in range(256)]
keep = keep[::2]

pre = check_core1(fs)
if not pre[2]:
    print("FAIL: core 1 already blocked before mem_info(1)", pre)
    raise SystemExit

term = InterruptTerm()
interrupted = False
completed = False
os.dupterm(term)
try:
    micropython.mem_info(1)
    completed = True
except KeyboardInterrupt:
    interrupted = True
finally:
    os.dupterm(None)

if not term.fired or not interrupted or completed:
    print(
        "FAIL: mem_info(1) was not interrupted mid-dump",
        "fired=%s interrupted=%s completed=%s" % (term.fired, interrupted, completed),
    )
    raise SystemExit

post = check_core1(fs)
if not post[2]:
    print("FAIL: core 1 blocked after interrupted mem_info(1) alloc_ok=%s vfs_ok=%s" % (post[0], post[1]))
else:
    print("PASS")
