# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Preview the camera on the screen and take a photo with a button.

Point the camera at something and press a button, and a JPEG appears on the
board's filesystem. Press again for another. ``appdev`` turns the board's
buttons into ordinary KEYDOWN events, the same ones a USB keyboard would
produce, and any key-down takes the photo, so nothing here depends on which
GPIO a button is. A board whose board_config publishes a ``keypad`` (the
ESP32-P4X-EYE's three buttons) gets it without asking; a board that only
publishes its BOOT button as ``boot_button`` has it wrapped in
``GPIOButtons`` below.

``appdev`` is the scheduler. It polls the inputs, dispatches the events and
keeps the program alive after the last line runs, so there is no ``while
True`` here. The preview runs on ``app.every()`` because repainting is
periodic work, and the shutter on ``app.on()`` because it happens when it
happens. A panel with its own framebuffer (a MIPI-DSI or RGB panel) takes the
preview straight into its scanout buffer; a small SPI screen gets it through a
buffer of the program's own and ``blit_rect()``. Either way,
``display_drv.show()`` puts it on the glass. The shutter handler only sets a
flag, and the next tick does the work, so all camera use stays in one place.

Hold the button for a moment: a preview frame takes tens of milliseconds, so
the button is read a handful of times a second, and a very quick tap can fall
between two reads. Ctrl-C can't stop the program, because ``appdev`` drives it
from a hardware timer. Press the board's reset button instead.

Needs: an ESP32-P4 board with a MIPI-CSI camera, a display, and a button
(a ``keypad`` or a ``boot_button``) set up in board_config, firmware built
with cameraio, and the ``appdev`` and ``keypad_gpio`` modules.

Run it:

    mpremote run camera_still.py

Press a button to take a photo, then fetch it:

    mpremote ls
    mpremote cp :photo_001.jpg .

Tested on: ESP32-P4X-EYE (OV2710 camera, 240x240 ST7789 SPI panel, its
buttons as the shutter) and Waveshare ESP32-P4-WIFI6-Touch-LCD-4B (IMX219
camera, 720x720 MIPI-DSI panel, BOOT as the shutter), both on OmniPython
firmware v1.30.0-preview.322.
"""

import uctypes

import appdev
import board_config
from omnipython import keys
from board_config import display_drv as display
from keypad_gpio import GPIOButtons

# Change these to match your setup.
QUALITY = 90  # 1 to 100; higher is sharper and larger
# The preview costs about 54 ms a frame, so a period below that would eat the
# scheduler the input polling shares.
PREVIEW_MS = 100  # milliseconds between preview frames

app = appdev.App(board_config)
cam = board_config.camera

# BOOT as a key, on a board that publishes it: the board hands over the raw
# input, and this app decides it is the shutter. A board keypad is already
# added by appdev.App.
boot_button = getattr(board_config, "boot_button", None)
if boot_button is not None:
    shutter_button = GPIOButtons({"shutter": (boot_button, keys.K_LCTRL)})
    app.add_keypad(shutter_button.read)

# Where the preview goes. On a panel with a framebuffer it is the panel's own
# scanout buffer: capture_scaled() scales the camera frame into it with the
# PPA, by DMA, so the live view costs the CPU one call. A screen without one
# gets a buffer of its own, copied to the screen with blit_rect(). The PPA
# writes only to memory that starts on a 64-byte boundary.
panel_buffers = display.framebuffers()
if panel_buffers is not None:
    framebuffer = panel_buffers[0]
else:
    size = display.width * display.height * 2
    memory = bytearray(size + 64)
    start = -uctypes.addressof(memory) % 64
    framebuffer = memoryview(memory)[start : start + size]

# The centred, screen-shaped part of the camera frame, so a wide sensor's
# picture isn't squeezed onto a square screen.
frame_w, frame_h = cam.size()[:2]
crop_w = min(frame_w, frame_h * display.width // display.height) & ~1
crop_h = min(frame_h, frame_w * display.height // display.width) & ~1
crop = ((frame_w - crop_w) // 2, (frame_h - crop_h) // 2, crop_w, crop_h)

# State shared by the button handler and the tick.
count = 0
shot_requested = False


def next_filename():
    """First unused photo_NNN.jpg.

    Deliberately not a counter starting at 1 each run: a board that reboots
    would silently overwrite yesterday's pictures, and that failure only
    surfaces when someone goes looking for one.
    """
    import os

    try:
        existing = set(os.listdir())
    except OSError:
        existing = set()
    n = 1
    while ("photo_%03d.jpg" % n) in existing:
        n += 1
    return "photo_%03d.jpg" % n


def shutter(_event):
    """The button. Records the request; the next tick does the work."""
    global shot_requested
    shot_requested = True


def take_photo():
    global count
    # A white frame, before the capture rather than after: it is the only
    # feedback there is on a board with no shutter sound, and it should mark
    # the moment the picture was taken.
    display.fill(0xFFFF)
    display.show()
    try:
        img = cam.capture_jpeg(QUALITY)
        if img is None:
            print("shutter: no frame")
            return
        # A truncated encode still returns bytes. A file that is the right
        # size but has no end-of-image marker fails much later, on somebody
        # else's computer.
        if img[:2] != b"\xff\xd8" or img[-2:] != b"\xff\xd9":
            print("shutter: encoder returned %d bytes that are not a JPEG" % len(img))
            return
        name = next_filename()
        with open(name, "wb") as f:
            f.write(img)
        count += 1
        print("%s  %d bytes  (%d this session)" % (name, len(img), count))
    finally:
        display.fill(0)


def tick(_=None):
    """The one place camera work happens: a photo, or a preview frame."""
    global shot_requested
    if shot_requested:
        shot_requested = False
        take_photo()
    elif cam.capture_scaled(framebuffer, display.width, display.height,
                            src_rect=crop, timeout=200) is not None:
        if panel_buffers is None:
            display.blit_rect(framebuffer, 0, 0, display.width, display.height)
        display.show()


# Run the shutter handler on a key press and the tick on a timer.
app.on(app.events.KEYDOWN, shutter)
app.every(PREVIEW_MS, tick)

print("Live view up. Press a button to take a picture.")
