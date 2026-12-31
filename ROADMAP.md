# Roadmap

Work here mostly follows bug reports and requests, so if something is broken
or missing for you, open an
[issue](https://github.com/PyDevices/omnipython-builds/issues).

## Firmware

- **Your own firmware from the firmware page.** A build you made, in a
  codespace or anywhere else, goes onto your board from the browser; it's
  planned on the [site's roadmap](https://github.com/PyDevices/PyDevices.github.io/blob/main/ROADMAP.md).
- **Firmware updates over Wi-Fi.** The board writes the new image to a spare
  partition and boots it, falling back to the old one if it fails to start.
- **About 9 MB more PSRAM on the ESP32-P4.** P4 firmware runs from PSRAM so a
  flash write can't stop the sound; letting the flash suspend its erase instead,
  as the ESP32-S3 builds do, would keep the sound going and free that PSRAM,
  if it holds up with the radio and display busy (on the ESP32-S31 and the
  P4X-EYE it didn't, #1167, #1171).
- **pdwidgets installs with mip.** 16 and 32 MB images stop freezing it, since
  an LVGL image has no use for it; code that imports it installs it first.
- **Generic ESP32-P4 firmware.** Pick the upstream variant for your chip
  revision and companion radio. Install a board config for your display and
  peripherals, and check its README for firmware compatibility.
- **One octal-PSRAM ESP32-S3 image per flash size.** The S3 Touch-LCD-4.3,
  Touch-LCD-7 and T-Embed builds give way to generic octal S3 images, with
  each board's parts in its board config.
- **One classic ESP32 image with PSRAM, at rated clocks.** It replaces the
  QT Py ESP32 Pico and Audio Kit builds.
- **Dev Kit and Pico on the generic C6 image.** Move the 32 KB task stack,
  SD power pin and drive strength into settings the image takes at run time.
- **P4 EYE on the generic C6 image.** Keep the EYE image available until
  the generic build can start its radio and record H.264 at 1080p and 720p.
- **Builds that stay.** The Pico Plus 2 W and Giga keep builds of their own.
- **Board folders in MicroPython's shape.** Each product gets a folder you can
  pass to stock `make BOARD_DIR=`. Board ids and firmware file names change.

## Native modules

- **More modules as native `.mpy` files.** tsmux, jpegio and pixelops install
  with mip, by architecture, on stock MicroPython, each from its own
  repository like pngio, gifio, ttfio, qrio, svgio, pymunk and picotts.

## Watching a board

- **A live camera through Miracast.** Send the CSI camera's picture to a TV or
  Windows Wireless Display with `castio.Cast`.

## Cameras on a computer

- **Camera capture in the desktop interpreters.** Media Foundation on Windows
  and V4L2 on Linux give `micropython` and `micropython.exe` a camera of their
  own, so the camera apps run there without CPython or ffmpeg.

## CircuitPython-compatible builds

[What builds today](docs/reference/modules.md#which-modules-build-on-circuitpython).
tflite and vision stay MicroPython-only: they are esp-vision's modules, not
ours to port.

- **castio casting on the ESP32-P4.** castio and h264enc build and encode there,
  but a cast can't start until CircuitPython drives the boards' ESP32-C6 radio.
- **More of usbhost on an ESP32-P4.** A wireless keyboard-and-mouse dongle
  works on the WIFI6 DEV-KIT and a webcam enumerates; reading a drive and a
  webcam's stream haven't been tried on CircuitPython there yet.
- **The USB host drivers on CircuitPython's own `usb.core`**, on the RP2040
  and i.MX: planned in [omnipython](https://github.com/PyDevices/omnipython/blob/main/ROADMAP.md#usb).

## CircuitPython 11's new modules, on MicroPython

The same names and arguments as CircuitPython 11, so code moves between the two.

- **`async_spi`.** Await an SPI transfer, so a display update or a sensor read
  doesn't hold up the rest of an asyncio program.
- **`usb_host_audio`.** Play to and record from a USB sound card or headset on
  a board's USB host port.
- **`audiopwmio` on the ESP32-S2 and S3.** Sound from a single pin, with no DAC
  or codec, for boards that have neither.

## tflite models

- **Small int8 models on the ESP32-S3:** the microWakeWord wake words,
  micro_speech, person_detection, MobileNet-v2 int8 and yamnet-cry-distill,
  which each run on an ESP32-P4 today.
- **More to try:** efficientdet-lite0, silero-vad, MoveNet and the MLPerf Tiny
  models, and int8 conversions of fp16 and fp32 models such as YuNet.
- **YAMNet's full 521-class int8 model.** The published yamnet-mel-int8-tflm
  conversion scores every class near 0.5; a fresh int8 conversion would run.
- **micro_speech's own int8 audio preprocessor.** It needs TFLM's Signal
  ops, which tflite doesn't register; until then `audioanalysis.Frontend` makes the
  same features.
- **tflite on the RP2350.** Small int8 models, such as the microWakeWord wake
  words and micro_speech, on a Pico 2 or Pico Plus 2 W, beside the ESP32-P4, S3
  and S31 it runs on today.

## picotts, speech on the board

- **Speech that starts sooner.** `say()` renders a whole sentence before it
  plays, which on an ESP32-S3 is 1 to 4 s of silence first; the engine runs at
  twice real time there, so a short lead would do.
- **picotts on the ESP32-P4 touch panels.** It already speaks on the ESP32-S3
  T-Embed and the P4 WIFI6 DEV-KIT; the panels with a built-in screen are next.

- **picotts as a desktop wheel.** Speech works on Windows and Linux with
  `say()`, not only on a board.

## ESP32-S31

- **USB device mode on the ESP32-S31.** `machine.USBDevice`, the USB network
  adapter and USB audio come back to the S31 once the TinyUSB release they need
  (0.21) builds on ESP-IDF 6; today's S31 firmware leaves them out.
- **One firmware image for every ESP32-S31 board.** The Touch-LCD-4.3C and the
  Zero take the same download, which sets its flash size, filesystem and REPL
  port (UART or USB) from the board it boots on, in place of two variants today.

## Bluetooth Classic

- **btclassic firmware for the Pico W and Pico 2 W.** The Pimoroni Pico Plus 2
  W's firmware has it today; a plain Pico W or Pico 2 W gets Bluetooth Classic
  from the firmware page too, without building its own.
- **Browse a device's files from an ESP32.** btclassic's `FileTransfer`
  browses and pulls files from a phone or PC on the RP2350 today; a classic
  ESP32 or ESP32-S31 does the same.
- **Two Bluetooth speakers at once.** A classic ESP32 or ESP32-S31 plays the
  same sound through two speakers or headphones, as a phone's dual audio does.
- **Wi-Fi or Bluetooth first, from Python.** Set which radio wins when both
  are busy: favour Wi-Fi so a board streaming Bluetooth audio serves pages
  faster, or favour Bluetooth to keep the audio smooth.

## Bluetooth LE

- Bluetooth 5 extended and periodic advertising, and the 2M and Coded PHYs, on
  the chips that have them (the S3, C3, C6 and S31). MicroPython's `bluetooth`
  module has no call for any of it today.
- L2CAP connection-oriented channels on ESP32 boards, for bulk transfers that
  GATT is too slow for. The GIGA's build already has them.

## USB device

- WebUSB and Microsoft OS 2.0 descriptors, so a web page or a Windows program
  can reach a board's vendor interface with no driver. It needs vendor control
  requests and a BOS descriptor in the runtime's USB device.

## Bluetooth LE Audio

- **A board as an LE Audio speaker or source,** for a computer, phone or
  earbuds that choose LE Audio over classic Bluetooth audio. It needs LE
  isochronous channels, which the ESP32-S31 has and the ESP32 and S3 don't.
- **Auracast broadcast and LC3.** A board sends one stream to every receiver in
  range, and plays one a phone or a hearing aid broadcasts, with the LC3 codec
  on the board. It needs the same LE isochronous support as an LE Audio speaker.

## Module roadmaps

The modules plan their own work; each roadmap is next to its code.

- [`audioif`](modules/audioif/ROADMAP.md), the audio hardware layer
- [`cameraio`](modules/cameraio/ROADMAP.md), the MIPI-CSI camera
- [`displayif`](modules/displayif/ROADMAP.md), the display buses and drivers
- [`usbhost`](modules/usbhost/ROADMAP.md), the USB host
