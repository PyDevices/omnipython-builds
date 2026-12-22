# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Make HLS segments from a prerecorded H.264 stream.

Split the supplied video into access units and write two MPEG-TS segments
and a playlist. The program prints the number of finished segments.

Needs: Unix MicroPython with tsmux, and this repository's test fixture.

Run it from the repository root:

    micropython modules/tsmux/examples/tsmux_canned.py
    ffplay stream.m3u8

Tested on: Unix MicroPython 1.29.0 with native x64 tsmux.
"""

import sys

import tsmux

sys.path.insert(0, "modules/tsmux/tests")
from tsmux_fixture import access_units, is_key

# Change these to match your setup.
VIDEO = "modules/tsmux/tests/canned_160x96.h264"
FPS = 30

# Read the prerecorded access units and add them to the segmenter.
with open(VIDEO, "rb") as video:
    units = access_units(video.read())
segmenter = tsmux.Segmenter(3, 1000)
for number, unit in enumerate(units):
    segmenter.add(unit, 90000 + number * 90000 // FPS, is_key(unit))

# Write the playlist and the completed segments it lists.
with open("stream.m3u8", "w") as playlist:
    playlist.write(segmenter.playlist())
for number in range(segmenter.first, segmenter.first + segmenter.count):
    with open("seg%d.ts" % number, "wb") as segment:
        segment.write(segmenter.segment(number))
print("Wrote stream.m3u8 and %d segments" % segmenter.count)
