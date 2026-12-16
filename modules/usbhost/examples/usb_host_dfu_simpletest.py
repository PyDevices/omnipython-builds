# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read the start of a board's flash through its DFU bootloader.

Print the memory regions, first bytes and SHA-256 of the application.
The example reads flash without erasing or programming it.

Needs: a board in DFU mode and MicroPython with usbhost and usbdev-host-dfu,
or CPython with omnipython-desktop, PyUSB and libusb.
Double-tap the reset button on an Arduino GIGA R1 to enter DFU mode.

Run it:

    mcuctl run --follow examples/usb_host_dfu_simpletest.py
    python examples/usb_host_dfu_simpletest.py

Success is a list of memory regions and the flash's SHA-256 hash. The
board stays in its bootloader afterwards. Reset it to run its program again.

Tested on: CPython 3.12.3 with an Arduino GIGA R1 WiFi in DFU mode,
and unix MicroPython v1.30.0-preview.395 without a device.
"""

import hashlib
import time

import usb.core
from usbdev.host.dfu import Dfu

# Change these to match your setup.
FULL_SPEED = True  # For a full-speed device behind an ESP32-P4 hub.
ADDRESS = 0x08000000  # where to start reading; the GIGA's bootloader starts at its firmware
LENGTH = 4096  # how many bytes to read

# A board needs time to enumerate devices. PyUSB uses the running host.
board = hasattr(usb.core, "start")
if board:
    usb.core.start(full_speed=FULL_SPEED)
try:
    if board:
        time.sleep(3)
    device = usb.core.find(custom_match=Dfu.match)
    if device is None:
        print("No DFU bootloader found")
    else:
        bootloader = Dfu(device)
        print("Memory:", bootloader.alternates())

        # Read the flash a block at a time and hash it.
        digest = hashlib.sha256()
        first = b""
        for block in bootloader.chunks(ADDRESS, LENGTH):
            digest.update(block)
            first = first or block[:16]
        print("First bytes:", first.hex())
        print("SHA-256:", digest.digest().hex())
        bootloader.close()
finally:
    if board:
        usb.core.stop()
