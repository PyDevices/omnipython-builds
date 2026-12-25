# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Concurrent two-thread write and readback check on /sd.

Writes two distinct files to /sd at the same time from two threads while
periodically triggering GC (including unclosed file finalisers), then reads
both files back byte-for-byte and checks directory entries, sizes and
statvfs.

Run on an ESP32 board with a microSD card installed:

    mcuctl run -d PORT tests/board/sdcard_two_writers.py --follow --timeout 120
"""

import _thread
import gc
import os
import time

TEST_DIR = "/sd/_two_writers_test"
CHUNKS = 64
CHUNK_SIZE = 4096
SMALL_FILES = 16
TIMEOUT_MS = 60_000


def make_chunk(seed, seq):
    buf = bytearray(CHUNK_SIZE)
    base = (seed + seq * 17) & 0xFF
    for i in range(CHUNK_SIZE):
        buf[i] = (base + (i * 31) + (i >> 8)) & 0xFF
    return buf


def writer(path, seed, result, done, do_gc=False):
    errors = []
    try:
        with open(path, "wb") as f:
            for seq in range(CHUNKS):
                buf = make_chunk(seed, seq)
                n = f.write(buf)
                if n != CHUNK_SIZE:
                    errors.append("short write %s at %d: %d" % (path, seq, n))
                    break
                if do_gc and (seq & 7) == 7:
                    gc.collect()
    except Exception as exc:
        errors.append("write %s failed: %r" % (path, exc))
    result.extend(errors)
    done[0] = True


def verify_file(path, seed):
    expected_len = CHUNKS * CHUNK_SIZE
    st = os.stat(path)
    if st[6] != expected_len:
        return "size mismatch %s: got %d expected %d" % (path, st[6], expected_len)
    got_buf = bytearray(CHUNK_SIZE)
    with open(path, "rb") as f:
        for seq in range(CHUNKS):
            n = f.readinto(got_buf)
            if n != CHUNK_SIZE:
                return "short read %s at %d: %d" % (path, seq, n)
            want = make_chunk(seed, seq)
            if got_buf != want:
                return "data mismatch %s at chunk %d" % (path, seq)
    return None


def churn_worker(prefix, seed, result, done):
    # Rapid create/write/close plus unclosed files left for GC finalisers.
    try:
        for i in range(SMALL_FILES):
            path = "%s_%02d.bin" % (prefix, i)
            payload = bytes(((seed + i + j) & 0xFF) for j in range(1024))
            f = open(path, "wb")
            f.write(payload)
            if (i & 3) != 0:
                f.close()
            else:
                # Leave for GC finaliser to close while the other thread writes.
                del f
                gc.collect()
    except Exception as exc:
        result.append("churn %s failed: %r" % (prefix, exc))
    done[0] = True


def remove_tree(path):
    try:
        names = os.listdir(path)
    except OSError:
        return
    for name in names:
        try:
            os.remove(path + "/" + name)
        except OSError:
            pass
    try:
        os.rmdir(path)
    except OSError:
        pass


def main():
    sd = None
    mounted_here = False
    faults = []

    try:
        if "sd" not in os.listdir("/"):
            import board_peripherals

            sd = board_peripherals.sdcard()
            os.mount(sd, "/sd")
            mounted_here = True

        remove_tree(TEST_DIR)
        os.mkdir(TEST_DIR)

        path_a = TEST_DIR + "/writer_a.bin"
        path_b = TEST_DIR + "/writer_b.bin"

        # Phase 1: two threads writing 256 KB each at the same time.
        t0 = time.ticks_ms()
        res_a = []
        res_b = []
        done_a = [False]
        _thread.start_new_thread(writer, (path_a, 0x33, res_a, done_a, False))
        writer(path_b, 0xA5, res_b, [False], True)

        wait_start = time.ticks_ms()
        while not done_a[0]:
            if time.ticks_diff(time.ticks_ms(), wait_start) > TIMEOUT_MS:
                faults.append("worker A timed out in phase 1")
                break
            time.sleep_ms(5)
        phase1_ms = time.ticks_diff(time.ticks_ms(), t0)
        faults.extend(res_a)
        faults.extend(res_b)

        # Read back and verify both files byte-for-byte.
        for path, seed in ((path_a, 0x33), (path_b, 0xA5)):
            err = verify_file(path, seed)
            if err:
                faults.append(err)

        # Phase 2: concurrent small-file churn + GC finalisers closing files.
        t1 = time.ticks_ms()
        churn_a = []
        churn_b = []
        done_c = [False]
        _thread.start_new_thread(churn_worker, (TEST_DIR + "/ca", 0x11, churn_a, done_c))
        churn_worker(TEST_DIR + "/cb", 0x77, churn_b, [False])

        wait_start = time.ticks_ms()
        while not done_c[0]:
            if time.ticks_diff(time.ticks_ms(), wait_start) > TIMEOUT_MS:
                faults.append("churn worker timed out in phase 2")
                break
            time.sleep_ms(5)
        gc.collect()
        phase2_ms = time.ticks_diff(time.ticks_ms(), t1)
        faults.extend(churn_a)
        faults.extend(churn_b)

        # Filesystem check: directory listing, sizes, statvfs and fresh probe file.
        names = sorted(os.listdir(TEST_DIR))
        expected_count = 2 + 2 * SMALL_FILES
        if len(names) != expected_count:
            faults.append("dir count mismatch: got %d expected %d" % (len(names), expected_count))
        for prefix, seed in (("ca", 0x11), ("cb", 0x77)):
            for i in range(SMALL_FILES):
                p = "%s/%s_%02d.bin" % (TEST_DIR, prefix, i)
                want = bytes(((seed + i + j) & 0xFF) for j in range(1024))
                with open(p, "rb") as f:
                    got = f.read()
                if got != want:
                    faults.append("churn mismatch on %s (len %d)" % (p, len(got)))
                    break

        sv = os.statvfs("/sd")
        probe = TEST_DIR + "/fs_check.bin"
        with open(probe, "wb") as f:
            f.write(b"sdcard-fs-ok")
        with open(probe, "rb") as f:
            if f.read() != b"sdcard-fs-ok":
                faults.append("post-test probe readback mismatch")
        os.remove(probe)

        print("phase1_ms=%d phase2_ms=%d entries=%d statvfs_free=%d" % (phase1_ms, phase2_ms, len(names), sv[3]))
    finally:
        remove_tree(TEST_DIR)
        if mounted_here:
            try:
                os.umount("/sd")
            except OSError:
                pass
            if sd is not None:
                try:
                    sd.deinit()
                except Exception:
                    pass

    if faults:
        for line in faults:
            print("FAULT:", line)
        print("FAIL", len(faults), "faults")
    else:
        print("PASS")


main()
