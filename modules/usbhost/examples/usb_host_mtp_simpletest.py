# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List a phone's photos and save the first one.

List the camera folder and copy one photo to the host. Unlock the
phone, select File transfer and allow access before running.

Needs: an Android phone and MicroPython with usbhost and usbdev-host-mtp,
or CPython with omnipython-desktop, PyUSB and libusb.

Run it:

    mcuctl run --follow examples/usb_host_mtp_simpletest.py
    python examples/usb_host_mtp_simpletest.py

Tested on: Waveshare ESP32-P4-WIFI6-DEV-KIT on MicroPython
v1.30.0-preview.160.gb70ae1aca6, CPython 3.12.3 and unix MicroPython
v1.30.0-preview.395 (both without a device).
"""

import time

import usb.core
from usbdev.host.mtp import MTP

# Change these to match your setup.
FILENAME = "photo.jpg"

# A board needs time to enumerate devices. PyUSB uses the running host.
board = hasattr(usb.core, "start")
if board:
    usb.core.start()
try:
    if board:
        time.sleep(3)
    device = usb.core.find(custom_match=MTP.match)
    if device is None:
        print("No MTP device found")
    else:
        phone = MTP(device)
        print("Phone:", phone.device_info()[:2])

        # List the camera folder's pictures, and copy the first to a file.
        photos = phone.photos()
        for handle in photos:
            info = phone.info(handle)
            print(info.name, info.size, "bytes")
        if photos:
            size = phone.get(photos[0], FILENAME)
            print("Saved", size, "bytes to", FILENAME)
        phone.close()
finally:
    if board:
        usb.core.stop()
