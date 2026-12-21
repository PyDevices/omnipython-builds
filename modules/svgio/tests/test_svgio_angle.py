# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""svgio: open(angle=) draws the picture turned, sharp, in a box that holds it.

    micropython test_svgio_angle.py [--out DIR]

Checks what one runtime can check alone:

- the size open() returns is the box that holds the turned picture, which a
  quarter turn swaps and which angle=0 and no angle leave alone;
- width=, height= and scale= still choose the size before the turn;
- a quarter turn is the unturned picture with its pixels moved, near enough
  that only the edge's anti-aliasing differs;
- a turn about the middle leaves the picture's centre where it was, and the
  drawing stays inside the box (nothing is cut off);
- artwork past the picture's own edge is cut off after the turn, as it is
  before it: a corner of the box outside the turned picture is empty;
- a picture drawn in bands is the picture drawn whole, and a second open()
  without angle gives the unturned picture back;
- bad angles raise, naming the problem.

With --out, every render in cases.py's ANGLE_CASES is written there, raw, for
check_svgio_angle.py to compare with resvg's drawing of the same turn.
"""

import sys

import svgio

HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
sys.path.insert(0, HERE)
from cases import ANGLE_CASES, angle_key, turned_size  # noqa: E402

OUT = None
_argv = getattr(sys, "argv", [])
if "--out" in _argv:
    OUT = _argv[_argv.index("--out") + 1]


def expect_raises(exc, fn, text):
    try:
        fn()
    except exc as e:
        assert text in str(e), (text, str(e))
        return
    raise AssertionError("expected %s naming %r" % (exc.__name__, text))


def render(d, name, size, angle):
    w, h = d.open(HERE + "/svg/" + name + ".svg", angle=angle, **{size[0]: size[1]})
    pixels, alpha = bytearray(w * h * 2), bytearray(w * h)
    d.decode(pixels, alpha)
    return pixels, alpha, w, h


d = svgio.SvgDecoder()

# The size: unturned, then each angle's box.
for name, size, angle in ANGLE_CASES:
    uw, uh = d.open(HERE + "/svg/" + name + ".svg", **{size[0]: size[1]})
    assert d.open(HERE + "/svg/" + name + ".svg", angle=0, **{size[0]: size[1]}) == (uw, uh)
    got = d.open(HERE + "/svg/" + name + ".svg", angle=angle, **{size[0]: size[1]})
    assert got == turned_size(uw, uh, angle), (name, size, angle, got)
    assert (d.width, d.height) == got
assert d.open(b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="10"><rect width="40" height="10"/></svg>', angle=90) == (10, 40)
assert d.open(b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="10"><rect width="40" height="10"/></svg>', angle=450) == (10, 40)
assert d.open(b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="10"><rect width="40" height="10"/></svg>', angle=-270) == (10, 40)

# A quarter turn is the picture's pixels moved: counter-clockwise, so the
# right edge goes to the top. A solid bar across the bottom lands on the right.
BAR = b'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="10"><rect x="0" y="6" width="20" height="4" fill="#00ff00"/></svg>'
w, h = d.open(BAR, angle=90)
assert (w, h) == (10, 20)
alpha = bytearray(w * h)
d.decode(None, alpha)
assert alpha[10 * w + 8] == 255 and alpha[10 * w + 1] == 0, "bottom edge goes to the right"
w, h = d.open(BAR, angle=-90)
alpha = bytearray(w * h)
d.decode(None, alpha)
assert alpha[10 * w + 1] == 255 and alpha[10 * w + 8] == 0, "bottom edge goes to the left"
w, h = d.open(BAR, angle=180)
alpha = bytearray(w * h)
d.decode(None, alpha)
assert alpha[1 * w + 10] == 255 and alpha[8 * w + 10] == 0, "bottom edge goes to the top"

# Quarter turns match the unturned picture's pixels moved, so the edge's
# anti-aliasing is all that can differ.
p0, a0, w0, h0 = render(d, "gear", ("width", 48), 0)
for angle in (90, 180, 270):
    p, a, w, h = render(d, "gear", ("width", 48), angle)
    near = 0
    for y in range(h):
        for x in range(w):
            if angle == 90:
                ox, oy = w0 - 1 - y, x
            elif angle == 180:
                ox, oy = w0 - 1 - x, h0 - 1 - y
            else:
                ox, oy = y, h0 - 1 - x
            if abs(a[y * w + x] - a0[oy * w0 + ox]) <= 64:
                near += 1
    assert near >= w * h * 0.98, (angle, near, w * h)

# The drawing stays inside the box: a turned square has its corners at the
# box's edge, and the middle of the picture stays the middle.
SQUARE = b'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="20" height="20" fill="#ff0000"/></svg>'
w, h = d.open(SQUARE, angle=45)
assert (w, h) == (29, 29), (w, h)
alpha = bytearray(w * h)
d.decode(None, alpha)
assert alpha[14 * w + 14] == 255
assert alpha[0] == 0 and alpha[w - 1] == 0
assert alpha[14 * w + 1] > 0 and alpha[14 * w + 27] > 0 and alpha[1 * w + 14] > 0 and alpha[27 * w + 14] > 0, "a corner is cut off"

# Artwork past the picture's edge stays cut off when the picture turns: a
# rectangle that fills far more than the 20 x 20 viewport leaves the box's
# corners empty, and a circle that is a half circle unturned stays one.
OVER = HERE + "/svg/overflow.svg"
w, h = d.open(OVER, angle=45)
assert (w, h) == (29, 29), (w, h)
alpha = bytearray(w * h)
d.decode(None, alpha)
for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (2, 2), (w - 3, 2)):
    assert alpha[y * w + x] == 0, ("corner", x, y, alpha[y * w + x])
assert alpha[14 * w + 14] == 255
# The turned square's corners reach the middle of each box edge.
assert alpha[14 * w + 3] == 255 and alpha[3 * w + 14] == 255
assert alpha[0 * w + 14] > 0 and alpha[14 * w + 0] > 0
# The same through bands.
bands = bytearray(w * h)
for first in range(0, h, 7):
    d.decode(None, bands, rows=(first, min(h, first + 7)))
assert bands == alpha, "bands differ in the cut-off edge"
# A quarter turn of a scaled square stays filled across the whole 21x21 box.
w, h = d.open(OVER, width=21, angle=90)
alpha = bytearray(w * h)
d.decode(None, alpha)
assert min(alpha) == 255, "a quarter turn of a filled square leaves it filled"

EDGE = HERE + "/svg/edge_circle.svg"
w, h = d.open(EDGE)
flat = bytearray(w * h)
d.decode(None, flat)
assert flat[10 * w + 1] == 255 and flat[10 * w + 12] == 0 and flat[10 * w + 5] == 255
w, h = d.open(EDGE, angle=90)
alpha = bytearray(w * h)
d.decode(None, alpha)
# Turned a quarter counter-clockwise, the left edge is the bottom: the half
# circle sits on the bottom and nothing is drawn past it.
assert alpha[(h - 2) * w + 10] == 255 and alpha[(h - 1) * w + 10] > 200
assert alpha[1 * w + 10] == 0, "the circle's missing half is drawn"
# At 45 degrees the half circle keeps its area: the whole circle is twice it.
w, h = d.open(EDGE, angle=45)
alpha = bytearray(w * h)
d.decode(None, alpha)
w0, h0 = d.open(EDGE)
half = bytearray(w0 * h0)
d.decode(None, half)
assert sum(alpha) < 1.1 * sum(half), "the circle's missing half is drawn"
assert sum(alpha) > 0.9 * sum(half), "the half circle is cut too far"

# Bands of a turned picture are the picture whole.
for name, size, angle in (("gear", ("width", 96), 30), ("linear", ("width", 128), -45)):
    p, a, w, h = render(d, name, size, angle)
    bp, ba = bytearray(w * h * 2), bytearray(w * h)
    step = max(1, h // 3 + 1)
    for first in range(0, h, step):
        d.decode(bp, ba, rows=(first, min(h, first + step)))
    assert bp == p and ba == a, "bands differ for %s %d" % (name, angle)

# The next open() without angle is the unturned picture again.
p, a, w, h = render(d, "gear", ("width", 48), 45)
w, h = d.open(HERE + "/svg/gear.svg", width=48)
again_p, again_a = bytearray(w * h * 2), bytearray(w * h)
d.decode(again_p, again_a)
assert (again_p, again_a) == (p0, a0)

# angle is not one of the size choices: it goes with any of them.
d.open(SQUARE, width=40, angle=30)
d.open(SQUARE, scale=2, angle=30)
d.open(SQUARE, height=40, angle=30)

# Errors say what is wrong, and a failed open() leaves nothing to decode.
expect_raises(ValueError, lambda: d.open(SQUARE, angle=float("nan")), "angle")
expect_raises(ValueError, lambda: d.open(SQUARE, angle=float("inf")), "angle")
expect_raises(TypeError, lambda: d.open(SQUARE, angle="90"), "")
expect_raises(ValueError, lambda: d.open(SQUARE, width=32000, angle=45), "32767")
expect_raises(RuntimeError, lambda: d.decode(bytearray(2 * 4)), "without open")

if OUT:
    for name, size, angle in ANGLE_CASES:
        pixels, alpha, w, h = render(d, name, size, angle)
        stem = "%s/%s" % (OUT, angle_key(name, size, angle))
        with open(stem + ".rgb565", "wb") as f:
            f.write(pixels)
        with open(stem + ".a8", "wb") as f:
            f.write(alpha)
print("svgio angle: all ok")
