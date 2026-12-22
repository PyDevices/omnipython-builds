# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Smoke test for mipidsi import (ESP32-P4 with MIPI DSI only).

Full panel bring-up requires the Waveshare ESP32-P4-WIFI6-Touch-LCD-4B hardware.
"""

import sys

print("displayif mipidsi smoke test")

try:
    from mipidsi import Bus, Display
except ImportError:
    print("mipidsi not available on this SoC (expected off ESP32-P4)")
    raise SystemExit(0)

assert Bus is not None
assert Display is not None
print("mipidsi ok on", sys.platform)


# ESP32-P4 with a live DSI panel only: a board config that builds the display
# as ``board_config.fb``. Anywhere else the section says why it skipped.
try:
    import board_config
    import time

    fb = board_config.fb
    fb.buffer_count
except (ImportError, AttributeError, NotImplementedError) as exc:
    print("no live DSI panel, skipping the panel section:", exc)
    raise SystemExit(0)

RED = 0xF800
BLUE = 0x001F


def pixel(buf, x, y):
    i = y * fb.row_stride + x * 2
    return buf[i] | (buf[i + 1] << 8)


# 1. Two buffers by default.
assert fb.buffer_count == 2, fb.buffer_count
print("buffer_count 2 ok")

# 2. present() and wait() swap the paint order.
before = fb.framebuffers()
fb.present()
fb.wait()
after = fb.framebuffers()
assert after[0] is before[1] and after[1] is before[0], "order did not swap"
print("framebuffers order swaps ok")

# 3. One present() and wait() takes about one frame period.
N = 30
t0 = time.ticks_us()
for _ in range(N):
    fb.present()
    fb.wait()
period_ms = time.ticks_diff(time.ticks_us(), t0) / N / 1000
print("present+wait: %.2f ms per flip" % period_ms)
assert 10 <= period_ms <= 25, period_ms

# 4. present() then refresh() keeps what fill_rect drew: the frame shown by
#    the flip is copied into the new back buffer.
fb.fill_rect(10, 10, 50, 50, RED)
fb.present()
fb.refresh()
back, front = fb.framebuffers()
assert pixel(back, 20, 20) == RED, hex(pixel(back, 20, 20))
assert pixel(front, 20, 20) == RED, hex(pixel(front, 20, 20))
fb.fill_rect(10, 10, 50, 50, BLUE)
fb.refresh()
back, front = fb.framebuffers()
assert pixel(back, 20, 20) == BLUE and pixel(front, 20, 20) == BLUE
print("present() then refresh() keeps fill_rect ok")

# 5. A cached buffer view goes stale after a flip; framebuffers()[0] does not.
cached = memoryview(fb)
fb.present()
fb.wait()
cached[0:2] = b"\x12\x34"
back, front = fb.framebuffers()
assert bytes(front[0:2]) == b"\x12\x34" and bytes(back[0:2]) != b"\x12\x34"
print("memoryview(display) is the front buffer after a flip ok")
print("mipidsi panel section ok")
