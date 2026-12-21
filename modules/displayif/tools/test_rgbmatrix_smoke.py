# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Smoke test the Feather ESP32-S3 FeatherWing rgbmatrix lifecycle and framebuffer."""

import gc
import sys

from rgbmatrix import RGBMatrix

print("displayif rgbmatrix smoke test")

# Feather ESP32-S3 FeatherWing 64x32 HUB75 pin map.
PINS = {
    "rgb_pins": (6, 5, 9, 11, 10, 12),
    "addr_pins": (8, 14, 15, 16),
    "clock_pin": 13,
    "latch_pin": 38,
    "output_enable_pin": 39,
}


def make_matrix(**kwargs):
    return RGBMatrix(width=64, bit_depth=1, doublebuffer=False,
                     serpentine=False, **PINS, **kwargs)


matrix = make_matrix(height=32, tile=1)
assert matrix.width == 64
assert matrix.height == 32
mv = memoryview(matrix)
assert len(mv) == 64 * 32
if hasattr(mv, "format"):
    assert mv.format == "H"
matrix.refresh()
print("single matrix refresh ok")
del mv
matrix.deinit()

tiled = make_matrix(tile=2)
assert tiled.height == 64
tiled.refresh()
tiled.deinit()
print("tiled matrix refresh ok")


try:
    make_matrix(framebuffer=bytes(64 * 32 * 2))
except (TypeError, ValueError):
    print("read-only framebuffer rejected")
else:
    raise AssertionError("read-only framebuffer accepted")


def external_matrix():
    # The view starts inside its exporter so retaining only the raw address is
    # insufficient to keep the exporter alive across collection.
    storage = bytearray(64 * 32 * 2 + 32)
    storage[16] = 0x34
    storage[17] = 0x12
    return make_matrix(framebuffer=memoryview(storage)[16:-16])


matrix = external_matrix()
gc.collect()
assert memoryview(matrix)[0] == 0x1234
matrix.fill_rect(0, 0, 1, 1, 0xF800)
assert memoryview(matrix)[0] == 0xF800
matrix.refresh()
matrix.deinit()
print("external framebuffer refresh after GC ok")

matrix = make_matrix(framebuffer=bytearray(64 * 32 * 2))
matrix.refresh()
matrix.deinit()
print("writable framebuffer after rejection ok")

print("rgbmatrix ok on", sys.platform)
