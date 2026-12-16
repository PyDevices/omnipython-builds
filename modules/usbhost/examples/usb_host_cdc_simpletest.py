# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Talk to a USB serial device on the host port.

Send a greeting to the first CDC-ACM device and print any reply.
A serial adapter uses BAUDRATE, while a board's console may ignore it.

Needs: a CDC-ACM device and MicroPython with usbhost and usbdev-host-cdc,
or CPython with omnipython-desktop, PyUSB and libusb.

Run it:

    mcuctl run --follow examples/usb_host_cdc_simpletest.py
    python examples/usb_host_cdc_simpletest.py

Tested on: Waveshare ESP32-P4-WIFI6-DEV-KIT on MicroPython
v1.30.0-preview.160.gb70ae1aca6, CPython 3.12.3 and unix MicroPython
v1.30.0-preview.395 (both without a device).
"""

import time

import usb.core
from multimer import ticks_diff, ticks_ms
from usbdev.host.cdc import Serial

# Change these to match your setup.
BAUDRATE = 115200
SECONDS = 15  # How long to listen.

# A board needs time to enumerate devices. PyUSB uses the running host.
board = hasattr(usb.core, "start")
if board:
    usb.core.start(classes=("cdc",))
try:
    if board:
        time.sleep(3)
    device = usb.core.find(custom_match=Serial.match)
    if device is None:
        print("No CDC device found")
    else:
        port = Serial(device, baudrate=BAUDRATE, timeout=20)
        try:
            # Send a greeting and listen for a reply.
            print("Wrote", port.write(b"hello from the USB host\r\n"), "bytes")
            total = 0
            start = ticks_ms()
            while ticks_diff(ticks_ms(), start) < SECONDS * 1000:
                data = port.read(256)
                if data:
                    total += len(data)
                    print("Received", data)
            print("Total bytes read:", total)
        finally:
            port.close()
finally:
    if board:
        usb.core.stop()
