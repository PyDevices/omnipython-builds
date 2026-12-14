# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check full-range P4 JPEG colours, padded rows and 640x480 decode time.

Copy the files in hardware/colour to /jpeg_colour on the board and run this
script.
"""

from time import ticks_diff, ticks_us

import jpegio
import uctypes

FIXTURES = "/jpeg_colour"
TOLERANCE = (1, 2, 1)  # native RGB565 levels, for IDCT and CSC rounding
BARS = (
    (0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0),
    (0, 0, 255), (15, 15, 15), (239, 239, 239), (128, 128, 128),
)
GREYS = (0, 255, 76, 150, 29, 15, 239, 128)


def load(name):
    with open("%s/%s.jpg" % (FIXTURES, name), "rb") as source:
        return source.read()


def rgb565(buf, pixel):
    pos = 2 * pixel
    word = buf[pos] | (buf[pos + 1] << 8)
    return word >> 11, (word >> 5) & 63, word & 31


def check_close(a, b, where):
    for first, second, tolerance in zip(a, b, TOLERANCE):
        assert abs(first - second) <= tolerance, (where, a, b)


def check_colours(name, bars, size=(127, 24)):
    data = load(name)
    sw = jpegio.JpegDecoder()
    hw = jpegio.JpegDecoder(hardware=True)
    w, h = sw.open(data)
    assert (w, h) == size
    tight = bytearray(w * h * 2)
    sw.decode(tight)

    assert hw.open(data) == (w, h)
    x, y, stride = 3, 2, w + 7
    inset = bytearray(b"\xa5" * (stride * (h + 3) * 2))
    hw.decode(inset, x=x, y=y, stride=stride)
    assert hw.hardware, name
    for row in range(h + 3):
        for col in range(stride):
            if not (y <= row < y + h and x <= col < x + w):
                pos = 2 * (row * stride + col)
                assert inset[pos] == inset[pos + 1] == 0xa5, (name, row, col)

    # Sample the middle of each bar, away from JPEG chroma edges.
    for bar, (r, g, b) in enumerate(bars):
        expected = r >> 3, g >> 2, b >> 3
        for row in (0, h // 2, h - 1):
            col = 16 * bar + 8
            reference = rgb565(tight, row * w + col)
            actual = rgb565(inset, (row + y) * stride + col + x)
            where = name, bar, row
            check_close(reference, expected, where)
            check_close(actual, reference, where)
            check_close(actual, expected, where)
    print("%s colours and stride OK" % name)


def time_decode(sampling):
    data = load("timing_" + sampling)
    hw = jpegio.JpegDecoder(hardware=True)
    assert hw.open(data) == (640, 480)
    size = 640 * 480 * 2
    # Cover both cache-line sizes the P4 supports.
    raw = bytearray(size + 127)
    start = -uctypes.addressof(raw) % 128
    aligned = memoryview(raw)[start:start + size]
    hw.decode(aligned)
    assert hw.hardware
    for dst, name in ((aligned, "aligned"), (memoryview(raw)[start + 1:start + 1 + size], "unaligned")):
        elapsed = 0
        for _ in range(10):
            hw.open(data)
            before = ticks_us()
            hw.decode(dst)
            elapsed += ticks_diff(ticks_us(), before)
            assert hw.hardware, name
        for bar, (r, g, b) in enumerate(BARS):
            actual = rgb565(dst, 240 * 640 + 80 * bar + 40)
            check_close(actual, (r >> 3, g >> 2, b >> 3), (name, bar))
        print("640x480 %s %s: %.2f ms/decode" % (sampling, name, elapsed / 10000))


for sampling in ("420", "422", "444"):
    check_colours("bars_" + sampling, BARS)
    check_colours("tall_" + sampling, BARS, (128, 29))
check_colours("bars_grey", [(v, v, v) for v in GREYS])
for sampling in ("420", "422", "444"):
    time_decode(sampling)
