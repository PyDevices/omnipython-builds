# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Share the board's files with your computer while the board writes a log.

``usbdev-device-mtp`` shows the board to your computer as a portable device, the
way a phone or a camera appears. Your computer browses the board's flash and
copies files on and off it, and the board keeps its filesystem the whole time,
so this script goes on appending to ``log.txt`` while you look. Success is the
board appearing under the board's name in your file manager, with ``log.txt``
growing each time you open it again.

Needs: a board with USB device support and the ``usbdev-device-mtp`` package.
Install it with ``mip`` if your firmware doesn't freeze it:

    mip.install("github:PyDevices/omnipython/packages/usb/usbdev-device-mtp")

Run it:

    mcuctl run examples/usb_device_mtp_simpletest.py

The board's serial port stays up beside the shared files
(``builtin_driver=True``), so the REPL keeps working over the same cable.

Tested on: LilyGO T-HMI (ESP32-S3) on MicroPython
v1.30.0-preview.322.gb9620707e3 (built 2026-12-07), plugged into a Windows 11
computer: Explorer showed the board as T-HMI, and log.txt copied off it with
all 60 lines.
"""

import time

import usb.device
from usbdev.device.mtp import MTPInterface

# Change these to match your setup.
LOG = "/log.txt"
SECONDS = 60  # how long to keep writing

# Hand the board's files to the computer, named after the board.
mtp = MTPInterface()
usb.device.get().init(mtp, builtin_driver=True)
print("Sharing files as", mtp.name)

# Keep writing while the computer browses. refresh() tells it what changed.
for second in range(SECONDS):
    with open(LOG, "a") as f:
        f.write("second %d\n" % second)
    mtp.refresh()
    time.sleep(1)
print("Wrote %d lines to %s" % (SECONDS, LOG))
