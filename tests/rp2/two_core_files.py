# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Both cores using files at once, on an rp2 board:
#
#     mcuctl run tests/rp2/two_core_files.py
#
# It takes about a minute, writes its files under /two_core_test and removes
# them, and ends with PASS or FAIL. A build without the filesystem lock fails
# within seconds, with OSErrors, wrong data or a hard fault that drops the
# connection.
import _thread
import gc
import os
import time

SECONDS = 30  # for each of the two parts
DIR = "two_core_test"


def body(tag, size):
    return bytes(tag + i % 23 for i in range(size))


A = (DIR + "/a", body(65, 7100))
B = (DIR + "/b", body(97, 5700))
W = DIR + "/w"
faults = []


def fault(what):
    if len(faults) < 100:
        faults.append(what)


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def check(path, data):
    with open(path, "rb") as f:
        if f.read() != data:
            fault("wrong data from " + path)


def read_b(n):
    check(*B)
    if os.stat(B[0])[6] != len(B[1]):
        fault("wrong size of " + B[0])


def change_files(n):
    data = A[1][: 600 + n % 900]
    write(W, data)
    check(W, data)
    os.rename(W, W + "2")
    if "w2" not in os.listdir(DIR):
        fault("listdir lost a file")
    os.remove(W + "2")
    check(*B)
    if n % 7 == 0:
        open(A[0], "rb").read(10)  # left open, for the collector to close
    if n % 25 == 0:
        gc.collect()


def part(name, main):
    count = [0, 0]  # passes on core 1, on core 0
    run = [True, True]

    def other():
        while run[0]:
            try:
                check(*A)
                os.listdir(DIR)
            except Exception as e:
                fault("core 1: %r" % e)
            count[0] += 1
        run[1] = False

    _thread.start_new_thread(other, ())
    start = last = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), start) < SECONDS * 1000:
        try:
            main(count[1])
        except Exception as e:
            fault("core 0: %r" % e)
        count[1] += 1
        if time.ticks_diff(time.ticks_ms(), last) >= 2000:
            last = time.ticks_ms()
            print(name, "passes", count, "faults", len(faults))
    run[0] = False
    while run[1]:
        time.sleep_ms(10)
    print(name, "done: passes", count, "faults", len(faults))


try:
    os.mkdir(DIR)
except OSError:
    pass
write(*A)
write(*B)

ticks = [0]


def tick(t):
    # A scheduled callback that uses a file, as a periodic task might.
    try:
        os.stat(B[0])
        ticks[0] += 1
    except Exception as e:
        fault("timer: %r" % e)


try:
    from machine import Timer

    timer = Timer(period=20, callback=tick)
except ImportError:
    timer = None

part("reads", read_b)
part("writes", change_files)

if timer:
    timer.deinit()
    print("timer callbacks", ticks[0])
    if not ticks[0]:
        fault("the timer callback never ran")
gc.collect()
for name in os.listdir(DIR):
    os.remove(DIR + "/" + name)
os.rmdir(DIR)
for what in faults[:10]:
    print(" ", what)
print("FAIL" if faults else "PASS", len(faults), "faults")
