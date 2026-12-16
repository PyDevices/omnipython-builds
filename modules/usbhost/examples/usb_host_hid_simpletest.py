# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Print the keys pressed on a USB keyboard.

Read a keyboard in boot protocol. Each line shows a HID usage code
and whether the key went down or up.

Needs: a USB keyboard and MicroPython with usbhost and usbdev-host-hid,
or CPython with omnipython-desktop, PyUSB and libusb.

Run it:

    mcuctl run --follow examples/usb_host_hid_simpletest.py
    python examples/usb_host_hid_simpletest.py

Type on the keyboard. Success is a line for each key going down and
coming up.

Tested on: CPython 3.12.3 with an Arduino GIGA R1 WiFi as a keyboard,
and unix MicroPython v1.30.0-preview.395 without a device.
"""

import time

import usb.core
from multimer import ticks_diff, ticks_ms
from usbdev.host.hid import KEY_DOWN, KEYBOARD, Device

# Change these to match your setup.
FULL_SPEED = True  # For a full-speed device behind an ESP32-P4 hub.
SECONDS = 20  # how long to listen

# A board needs time to enumerate devices. PyUSB uses the running host.
board = hasattr(usb.core, "start")
if board:
    usb.core.start(full_speed=FULL_SPEED, classes=("hid",))
try:
    if board:
        time.sleep(3)
    device = usb.core.find(custom_match=Device.match(KEYBOARD))
    if device is None:
        print("No keyboard found")
    else:
        keyboard = Device(device, protocol=KEYBOARD, boot=True)
        print("Keyboard:", device.manufacturer, device.product)

        # Print each key event: its HID usage code, and down or up.
        start = ticks_ms()
        while ticks_diff(ticks_ms(), start) < SECONDS * 1000:
            event = keyboard.read(50)
            if event:
                print("key 0x%02x" % event[1], "down" if event[0] == KEY_DOWN else "up")
        keyboard.close()
finally:
    if board:
        usb.core.stop()
