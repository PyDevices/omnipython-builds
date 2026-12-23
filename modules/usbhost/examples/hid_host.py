# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a USB keyboard on the host port as OmniPython key events.

A keyboard plugged into the board produces the same ``inputevents.Key``
records as an SDL keyboard on the desktop, so application code is the same
on both.
``usbdev.host.hid`` delivers key presses and releases as ``adafruit_hid``
Keycode values, and ``KeyboardEvents`` below turns each into the matching
``inputevents.Key``. Type on the keyboard and each press and release prints.

A keyboard on a host doesn't light its own Caps Lock: the host tells it to.
Pressing Caps, Num or Scroll Lock here toggles that LED with ``set_leds()``.
When more keys are held than a report can carry, a keyboard fills every slot
with ErrorRollOver (``0x01``). ``usbdev.host.hid`` ignores that report and keeps
what it had, so the eventual releases still balance.

Needs: a board with USB host support (firmware built with usbhost) and the
``inputevents`` and ``keycodes`` modules. Use a commercial keyboard or a board
running ``usb_device_hid_simpletest.py``. An ESP32-S3 needs a powered hub
or OTG adapter. An ESP32-P4 needs the keyboard on a host port that supplies 5 V.
Behind a hub a P4 reaches a full-speed keyboard with split transactions; a P4
firmware built on ESP-IDF's own USB host library has none, and there you set
``FULL_SPEED = True`` below.

Run it:

    mcuctl run examples/hid_host.py

Then type on the keyboard.

Tested on: an ESP32-P4-WIFI6-DEV-KIT on MicroPython
v1.30.0-preview.160.gb70ae1aca6 (built 2026-10-21), with FULL_SPEED = True and
an HP wireless keyboard dongle behind its onboard hub: the keyboard was found
and opened. No key was typed, so the key reports are untested.
"""

import time

import inputevents
import keycodes
import usb.core
from usbdev.host.hid import KEY_DOWN, KEY_UP, KEYBOARD, Device

# Change these to match your setup.
# True when the device is behind a hub on an ESP32-P4: the host then runs at
# full speed, so the hub passes a full-speed device through. Plugged straight
# into the port, or on an S3, leave it False.
FULL_SPEED = False

# HID usage of each lock key, and its bit in the keyboard's LED report.
_LOCKS = {0x53: 0x01, 0x39: 0x02, 0x47: 0x04}   # Num, Caps, Scroll


class KeyboardEvents:
    """Turns ``usbdev.host.hid`` events into ``inputevents.Key`` records.

    A key event carries the key's HID usage (an ``adafruit_hid`` Keycode) and
    the modifiers held after its report. Modifier keys are events of their
    own (usages 0xE0-0xE7), as SDL gives them, with the usage as the
    scancode. Mouse and media-key events aren't keys and come out as None.
    """

    def feed(self, ev):
        kind, usage = ev[0], ev[1]
        if kind != KEY_DOWN and kind != KEY_UP:
            return None
        pressed = inputevents.KEYDOWN if kind == KEY_DOWN else inputevents.KEYUP
        mod = keycodes.hid_modifiers(ev[2])
        if 0xE0 <= usage <= 0xE7:
            code = keycodes.HID_MODIFIERS[usage - 0xE0][1]
            return inputevents.Key(pressed, keycodes.keyname(code), code, mod, usage, None)
        code = keycodes.hid_keycode(usage)
        name = keycodes.keyname(code) if code is not None else "Unknown"
        # The HID usage is the hardware scancode; no window, as this didn't
        # come from a display.
        return inputevents.Key(pressed, name, code, mod, usage, None)


def find_keyboard(timeout_ms=15000):
    deadline = time.ticks_add(time.ticks_ms(), timeout_ms)
    while time.ticks_diff(deadline, time.ticks_ms()) > 0:
        dev = usb.core.find(custom_match=Device.match(KEYBOARD))
        if dev is not None:
            return dev
        time.sleep_ms(250)
    return None


def main(seconds=30):
    usb.core.start(full_speed=FULL_SPEED, classes=("hid",))
    dev = find_keyboard()
    if dev is None:
        print("no keyboard found")
        usb.core.stop()
        return

    # Open the keyboard in boot protocol, which every keyboard supports.
    kbd = Device(dev, protocol=KEYBOARD, boot=True)
    print("keyboard %04x:%04x %s %s -- type on it for %d s"
          % (dev.idVendor, dev.idProduct, dev.manufacturer, dev.product, seconds))
    # Decode each report into a key event and print it. A lock key also
    # flips its LED.
    decoder = KeyboardEvents()
    leds = 0
    t0 = time.ticks_ms()
    try:
        while time.ticks_diff(time.ticks_ms(), t0) < seconds * 1000:
            raw = kbd.read(20)
            ev = decoder.feed(raw) if raw else None
            if ev is None:
                continue
            kind = "DOWN" if ev.type == inputevents.KEYDOWN else "UP"
            print("  %s %-12s key=0x%02x mod=0x%02x scancode=%s"
                  % (kind, ev.name, ev.key or 0, ev.mod, ev.scancode))
            if ev.type == inputevents.KEYDOWN and ev.scancode in _LOCKS:
                leds ^= _LOCKS[ev.scancode]
                try:
                    kbd.set_leds(leds)
                except usb.core.USBError:
                    pass    # a keyboard with no LEDs may refuse the report
    finally:
        kbd.close()
        usb.core.stop()
        print("done")


if __name__ == "__main__":
    main()
