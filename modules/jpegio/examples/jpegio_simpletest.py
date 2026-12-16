# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Decode a JPEG at full size and as a thumbnail.

With an encoder, save a colour gradient as a JPEG and read it back.
CircuitPython decodes a small red square included below.

Needs: jpegio on MicroPython or CircuitPython, or CPython 3.12.3 with
omnipython-desktop and Pillow.

Run it:

    mpremote run jpegio_simpletest.py
    mpremote cp :gradient.jpg .
    python jpegio_simpletest.py

Tested on: CPython 3.12.3, unix MicroPython v1.30.0-preview.395 and
CircuitPython 11.0.0.
"""

import jpegio

# Change these to match your setup.
WIDTH = 64
HEIGHT = 48
QUALITY = 80  # 1 to 100
FILENAME = "gradient.jpg"


def rgb565(red, green, blue):
    return ((red & 0xF8) << 8) | ((green & 0xFC) << 3) | (blue >> 3)


if hasattr(jpegio, "JpegEncoder"):
    # Draw a red and green gradient in little-endian RGB565.
    picture = bytearray(WIDTH * HEIGHT * 2)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            color = rgb565(x * 255 // WIDTH, y * 255 // HEIGHT, 64)
            offset = (y * WIDTH + x) * 2
            picture[offset] = color & 255
            picture[offset + 1] = color >> 8
    jpeg = jpegio.JpegEncoder(quality=QUALITY).encode(picture, WIDTH, HEIGHT)
    with open(FILENAME, "wb") as file:
        file.write(jpeg)
    print("Saved", len(jpeg), "bytes to", FILENAME)
    source = FILENAME
else:
    # CircuitPython decodes into a displayio bitmap.
    import binascii
    import displayio

    source = binascii.a2b_base64(
        b"/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
        b"Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwh"
        b"MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAAR"
        b"CAAQABADASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAA"
        b"AAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAABgf/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oA"
        b"DAMBAAIRAxEAPwCLAGVxf//Z"
    )

# Reopen the JPEG for each decode. Scale 3 divides each dimension by eight.
decoder = jpegio.JpegDecoder()
for scale in (0, 3):
    width, height = decoder.open(source)
    width, height = width >> scale, height >> scale
    if hasattr(jpegio, "JpegEncoder"):
        pixels = bytearray(width * height * 2)
        decoder.decode(pixels, scale)
        corner = pixels[-2] | (pixels[-1] << 8)
    else:
        pixels = displayio.Bitmap(width, height, 65536)
        decoder.decode(pixels, scale)
        corner = pixels[width - 1, height - 1]
    print("Decoded %dx%d, bottom-right pixel 0x%04X" % (width, height, corner))
