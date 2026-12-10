# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Zoom into the middle of the picture, in hardware.

``capture_scaled(..., src_rect=(x, y, w, h))`` crops the camera frame and
scales the crop to fill the panel in one pass of the P4's Pixel Processing
Accelerator, so digital zoom costs no more than the plain preview. The
program steps from 1x to 4x and back, keeping the panel's shape, and prints
the crop and the frame rate at each step. Success is the picture on the
panel moving closer at each step with the frame rate holding steady.

Needs: an ESP32-P4 board with a MIPI-CSI camera and a display, both set up
in board_config (an SPI panel works too, a little slower), and firmware
built with cameraio and pixelops.

Run it:

    mpremote run camera_zoom.py

Tested on: ESP32-P4X-EYE (OV2710 camera, 240x240 ST7789 SPI panel) on
OmniPython firmware v1.30.0-preview.322.
"""

import time
import uctypes

import board_config
from board_config import display_drv as display

# Change these to match your setup.
ZOOMS = (1, 1.5, 2, 3, 4, 2, 1)  # the steps, as magnification
HOLD_MS = 2000  # how long each step stays on the panel
SWAP = False  # True for a panel buffer that takes RGB565 big-endian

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
frame_w, frame_h = cam.size()[:2]


def crop_for(zoom):
    """The centred block of the frame to show at this zoom, panel-shaped."""
    # The largest panel-shaped block the frame holds is 1x.
    if frame_w * display.height >= frame_h * display.width:
        h = frame_h
        w = frame_h * display.width // display.height
    else:
        w = frame_w
        h = frame_w * display.height // display.width
    # Zooming in shrinks it; even sizes keep the PPA's work simple.
    w = int(w / zoom) & ~1
    h = int(h / zoom) & ~1
    return ((frame_w - w) // 2, (frame_h - h) // 2, w, h)


try:
    for zoom in ZOOMS:
        crop = crop_for(zoom)
        frames = 0
        start = time.ticks_ms()
        # Show this zoom for a while, counting the frames that reach the panel.
        while time.ticks_diff(time.ticks_ms(), start) < HOLD_MS:
            if cam.capture_scaled(framebuffer, display.width, display.height,
                                  src_rect=crop, swap=SWAP, timeout=500) is None:
                continue
            if not buffers:
                display.blit_rect(framebuffer, 0, 0, display.width, display.height)
            display.show()
            frames += 1
        elapsed = time.ticks_diff(time.ticks_ms(), start)
        print("%.1fx: crop %s, %.1f fps" % (zoom, crop, frames * 1000 / elapsed))
finally:
    # Release the camera for the next program.
    cam.deinit()
