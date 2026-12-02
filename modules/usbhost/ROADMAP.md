# Roadmap

What's planned for the USB host under `usb.core`. Plans for the class
packages themselves are in omnipython's roadmap.

- `usb.core` on the RP2040 and RP2350 through TinyUSB's host, so a Pico reads a
  keyboard, gamepad or drive on its USB port with the same class packages. The
  Arduino GIGA already runs on it; other ports and isochronous streams follow.
- The FIFO split chosen per stream rather than per `start()`, so a camera and
  a USB Audio 2.0 speaker can share one session.
- Isochronous IN of two and three transactions a microframe on the ESP32-P4, so a camera's
  uncompressed 640x480 at 30 frames a second (18 MB/s) fits; today the host takes one.
- Host and device at once on every ESP32-P4 board that brings both of the
  chip's USB ports out, chosen in its board config
  ([how it works](docs/host.md#host-and-device-at-once-on-the-esp32-p4)).

Bugs, and things you need that don't work yet, go to
[issues](https://github.com/PyDevices/omnipython-builds/issues).
