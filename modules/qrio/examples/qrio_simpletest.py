# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a QR code from a picture.

Draws a small QR code into an RGB565 buffer, the pixel format most cameras
give you, and reads it back with ``qrio.QRDecoder``. The program prints the
text in the code and where the code sits in the picture. To read a camera
instead, pass each frame from your camera to ``decoder.decode`` with the
``pixel_policy`` that matches its pixel format.

Needs: MicroPython built with qrio (``--modules qrio`` or ``all``), or
CircuitPython built with ``CIRCUITPY_QRIO``, or CPython with qrio installed
(``pip install ./modules/qrio``).

Run it:

    mpremote run qrio_simpletest.py

Success is a line reading ``0123456789012345``, then its four corners.

Tested on: CPython 3.12 with qrio installed from this repository, and a
Waveshare ESP32-P4-WIFI6-DEV-KIT on OmniPython MicroPython and on
CircuitPython 11.0.0.
"""

import qrio

# Change these to match your setup.
SCALE = 4  # pixels along each side of a module in the drawn picture

# One QR code, a row of 21 modules to a number, the leftmost in bit 20.
CODE = (
    0x1fd17f, 0x105a41, 0x175f5d, 0x17555d, 0x174f5d, 0x105541, 0x1fd57f,
    0x000000, 0x19c12f, 0x1b11cf, 0x135133, 0x03bf10, 0x1b66e3, 0x00131f,
    0x1fca6c, 0x1054ec, 0x1755f1, 0x1749cf, 0x17459c, 0x105f16, 0x1fde43,
)
QUIET = 4  # modules of white around the code

# Draw it, black on white, in RGB565 in the chip's own byte order.
side = (len(CODE) + 2 * QUIET) * SCALE
picture = bytearray(b"\xff\xff" * side * side)
for row, bits in enumerate(CODE):
    for column in range(len(CODE)):
        if bits >> (len(CODE) - 1 - column) & 1:
            for dy in range(SCALE):
                start = (((QUIET + row) * SCALE + dy) * side + (QUIET + column) * SCALE) * 2
                picture[start : start + SCALE * 2] = bytes(SCALE * 2)

# Make a decoder for pictures of this size, and read the picture with it.
decoder = qrio.QRDecoder(side, side)
for code in decoder.decode(picture, qrio.PixelPolicy.RGB565):
    print(code.payload.decode())

# Ask where each code is: its corners, clockwise from the top left.
for place in decoder.find(picture, qrio.PixelPolicy.RGB565):
    print(place.top_left_x, place.top_left_y, place.top_right_x, place.top_right_y)
    print(place.bottom_right_x, place.bottom_right_y, place.bottom_left_x, place.bottom_left_y)
