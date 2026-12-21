# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Write a short animated GIF, then play it back.

Draws a white bar that steps across a blue background, one frame per
step, and saves the frames with ``gifio.GifWriter``. Then it opens the
file with ``gifio.OnDiskGif``, plays every frame and checks each one
against what was drawn. A GIF from GifWriter has 128 colours, so the
picture uses ones that come back exactly.

Needs: a MicroPython firmware built with gifio (``--modules gifio`` or
``all``).

Run it:

    mpremote run gifio_simpletest.py
    mpremote cp :bar.gif .

Tested on: the MicroPython unix port, built with ``--modules gifio``, and
an ESP32-P4-WIFI6-DEV-KIT.
"""

import gifio

# Change these to match your setup.
WIDTH = 64
HEIGHT = 32
FRAMES = 8
DELAY = 0.1  # seconds each frame stays up
FILENAME = "bar.gif"

# RGB565 colours.
BLUE = 0x001F
WHITE = 0xFFFF


def draw(step):
    """Return one frame: a white bar at its place for this step."""
    picture = bytearray(WIDTH * HEIGHT * 2)
    bar = WIDTH // FRAMES
    for y in range(HEIGHT):
        for x in range(WIDTH):
            color = WHITE if step * bar <= x < (step + 1) * bar else BLUE
            i = (y * WIDTH + x) * 2
            picture[i] = color & 0xFF
            picture[i + 1] = color >> 8
    return picture


# Write the animation. Leaving the with block finishes the file.
frames = [draw(step) for step in range(FRAMES)]
with gifio.GifWriter(FILENAME, WIDTH, HEIGHT, gifio.RGB565) as writer:
    for picture in frames:
        writer.add_frame(picture, DELAY)
print("Wrote %d frames to %s" % (FRAMES, FILENAME))

# Play it back. next_frame() draws the next frame into gif.bitmap, the
# same RGB565 buffer every time, and returns how long to show it.
with gifio.OnDiskGif(FILENAME) as gif:
    print("Opened %dx%d, %d frames, %.1f s" % (gif.width, gif.height, gif.frame_count, gif.duration))
    matched = 0
    for picture in frames:
        delay = gif.next_frame()
        if gif.bitmap == picture and abs(delay - DELAY) < 0.001:
            matched += 1

if matched == FRAMES:
    print("Played %d frames, every pixel matches" % matched)
else:
    print("Played %d frames, but only %d match" % (FRAMES, matched))
