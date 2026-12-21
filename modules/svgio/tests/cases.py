# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The renders svgio's tests compare with the reference PNGs: (name, width).

`name` is a file in svg/, rendered `width` pixels wide with the height that
follows. make_references.py renders the same list with resvg into
references/. Every file here reads in both renderers alike: paths, basic
shapes, solid fills and strokes, linear and radial gradients, opacity and
transforms.
"""

import math

CASES = (
    ("circle", 48),
    ("wifi", 48),
    ("battery", 48),
    ("home", 48),
    ("gear", 48),
    ("gear", 96),
    ("linear", 64),
    ("linear", 128),
    ("radial", 48),
    ("transform", 40),
    ("transform", 80),
    ("opacity", 40),
    ("curves", 24),
    ("curves", 48),
    ("gauge", 200),
    ("gauge", 400),
)

# Cases also rendered with no alpha buffer, blended over this RGB565 grey.
BLENDED = ("wifi", "opacity", "radial")
BACKGROUND = 0x8410

# Renders turned with open(angle=): (name, how big, degrees counter-clockwise).
# "how big" is the one keyword open() takes for the size before the turn.
ANGLE_CASES = (
    ("gear", ("width", 48), 0),
    ("gear", ("width", 48), 90),
    ("gear", ("width", 48), 180),
    ("gear", ("width", 48), 270),
    ("gear", ("width", 48), 30),
    ("gear", ("width", 48), 45),
    ("gear", ("width", 48), -45),
    ("gear", ("scale", 2.0), 45),
    ("linear", ("width", 64), 90),
    ("linear", ("width", 64), 30),
    ("linear", ("height", 20), -45),
    ("radial", ("width", 48), 135),
    ("wifi", ("width", 48), 20),
    ("transform", ("width", 40), 60),
    ("gauge", ("width", 200), 15),
    # Artwork past the viewport's edge is cut off after the turn too.
    ("overflow", ("width", 20), 45),
    ("overflow", ("width", 20), 90),
    ("overflow", ("width", 21), 90),
    ("overflow", ("width", 20), 30),
    ("edge_circle", ("width", 20), 45),
    ("edge_circle", ("width", 20), 90),
    ("edge_circle", ("width", 20), 180),
)


def angle_key(name, size, angle):
    """The file name stem a turned render is saved under."""
    return "%s-%s%s-a%d" % (name, size[0][0], size[1], angle)


def turned_size(width, height, angle):
    """The box that holds a width x height picture turned `angle` degrees."""
    r = math.radians(angle)
    c, s = abs(math.cos(r)), abs(math.sin(r))
    if angle % 90 == 0:
        c, s = round(c), round(s)
    return int(math.ceil(width * c + height * s - 0.001)), int(math.ceil(width * s + height * c - 0.001))
