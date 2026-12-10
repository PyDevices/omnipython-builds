# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Move contrast, saturation, brightness and hue on the live picture.

``cam.color()`` drives the ESP32-P4 ISP's colour block, which works on the
picture after gamma, on every sensor, so it is what a camera's picture
settings menu moves. The program shows the camera on the panel and steps
each setting through a few values in turn, printing each one, then puts the
picture back as it was. Success is the picture on the panel changing as the
printed values say: flatter and punchier, grey and vivid, darker and
lighter, then its colours turning round the wheel.

Needs: an ESP32-P4 board with a MIPI-CSI camera and a display, both set up
in board_config (an SPI panel works too, a little slower), and firmware
built with cameraio and pixelops.

Run it:

    mpremote run camera_color.py

Tested on: ESP32-P4X-EYE (OV2710 camera, 240x240 ST7789 SPI panel) on
OmniPython firmware v1.30.0-preview.322.
"""

import time
import uctypes

import board_config
from board_config import display_drv as display

# Change these to match your setup.
HOLD_MS = 1500  # how long each value stays on the panel
SWAP = False  # True for a panel buffer that takes RGB565 big-endian

# Each setting and the values to show, in the colour block's own units.
STEPS = (
    ("contrast", (64, 128, 200)),  # 0..255, 128 leaves it as it is
    ("saturation", (0, 128, 255)),  # 0..255, 0 is grey
    ("brightness", (-80, 0, 80)),  # -128..127
    ("hue", (0, 90, 180, 270)),  # degrees round the colour wheel
)

cam = board_config.camera
# Draw into the panel's own buffer where it has one (MIPI DSI, RGB), or into
# one of ours that is copied to the panel (SPI). The PPA writes only to
# memory that starts on a 64-byte boundary.
buffers = display.framebuffers()
if buffers:
    framebuffer = buffers[0]
else:
    size = display.width * display.height * 2
    memory = bytearray(size + 64)
    start = -uctypes.addressof(memory) % 64
    framebuffer = memoryview(memory)[start : start + size]


def show(ms):
    """Paint what the camera sees for ms milliseconds."""
    end = time.ticks_add(time.ticks_ms(), ms)
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        if cam.capture_scaled(framebuffer, display.width, display.height,
                              swap=SWAP, timeout=500) is not None:
            if not buffers:
                display.blit_rect(framebuffer, 0, 0, display.width, display.height)
            display.show()


try:
    # Keep the starting settings, to put them back at the end.
    start = cam.color()
    print("starting from", start)

    # Step each setting through its values, the others as they started.
    for name, values in STEPS:
        for value in values:
            print("%s = %d" % (name, value))
            cam.color(**{name: value})
            show(HOLD_MS)
        cam.color(**{name: start[name]})

    print("back to", cam.color(**start))
finally:
    # Release the camera for the next program.
    cam.deinit()
