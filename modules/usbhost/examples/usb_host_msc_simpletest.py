# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Find a USB drive and list its files on MicroPython.

On a computer, identify the drive without taking it from the operating
system. On MicroPython, print its size and list its files read-only.

Needs: a USB drive and MicroPython with usbhost and usbdev-host-msc,
or CPython with omnipython-desktop, PyUSB and libusb.
Use a FAT drive on MicroPython. Its FAT driver can't mount exFAT.

Run it:

    mcuctl run --follow examples/usb_host_msc_simpletest.py
    python examples/usb_host_msc_simpletest.py

Success is the drive's size and its files listed on MicroPython, or the
drive's vendor and product IDs on CPython.

Tested on: CPython 3.12.3 with an Adafruit Qualia ESP32-S3,
and unix MicroPython v1.30.0-preview.395 without a device.
"""

import os
import time

import usb.core
from usbdev.host.msc import Drive

# Change these to match your setup.
FULL_SPEED = True  # For a full-speed device behind an ESP32-P4 hub.
MOUNT = "/usb"

# A board needs time to enumerate devices. PyUSB uses the running host.
board = hasattr(usb.core, "start")
if board:
    usb.core.start(full_speed=FULL_SPEED, classes=("msc",))
try:
    if board:
        time.sleep(3)
    device = usb.core.find(custom_match=Drive.match)
    if device is None:
        print("No USB drive found")
    elif not board:
        print("USB drive %04x:%04x found. Use your computer to browse its files." %
              (device.idVendor, device.idProduct))
    else:
        import vfs

        drive = Drive(device)
        print("Drive:", drive.blocks * drive.block_size // 1024, "KiB")

        # Mount it read-only, list the top folder, and let it go.
        vfs.mount(vfs.VfsFat(drive), MOUNT, readonly=True)
        try:
            for name, kind, _, size in os.ilistdir(MOUNT):
                print(name, "(folder)" if kind == 0x4000 else "%d bytes" % size)
        finally:
            vfs.umount(MOUNT)
finally:
    if board:
        usb.core.stop()
