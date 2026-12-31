# Modules

The short names `--modules` takes. Each is a directory in `modules/`, either
tracked here or linked from a sibling checkout or cloned at the commit in
`DEPENDENCIES.lock`. [Choose modules](../guides/choose-modules.md) says how to pick.

## C modules that live here

| Module | What it is |
|---|---|
| [`audioif`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/audioif) | The audio hardware under the audio pump, with CircuitPython's `audiobusio.I2SOut` and `audioi2sin.I2SIn` on top. |
| [`btclassic`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/btclassic) | Bluetooth Classic: the radio, an audio sink that plays a phone or computer with its track, cover art and controls (A2DP and AVRCP), and a hands-free unit for the phone's calls, both ways (HFP). Classic ESP32. Opt-in: a firmware with it has no `bluetooth` (BLE) module. |
| [`cameraio`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/cameraio) | A MIPI-CSI camera as a MicroPython object, on the ESP32-P4. |
| [`castio`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/castio) | Casts an ESP32-P4's screen and sound to a TV over Wi-Fi Display, or serves them as live HLS. |
| [`displayif`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/displayif) | The display buses and panels under `displaydev` (SPI, I2C, i80, dot-clock RGB, MIPI-DSI, RGB matrix, SDL2). The dot-clock, MIPI-DSI and RGB matrix modules keep CircuitPython's names. |
| [`h264enc`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/h264enc) | RGB565 frames to H.264 on the ESP32-P4's hardware encoder. |
| [`jpegio`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/jpegio) | JPEG decode and encode, with CircuitPython's `jpegio` API. |
| [`mdns`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/mdns) | Find and advertise services on the local network, with CircuitPython's `mdns` API (esp32, rp2, unix, windows). |
| [`offheap`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/offheap) | Byte buffers outside the garbage-collected heap, so big pixel buffers don't slow every collection (esp32, unix, windows, webassembly). |
| [`openthread`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/openthread) | A Thread network node on the ESP32-S31's own 802.15.4 radio: form or join a network, read the node's role, and send UDP between nodes. Opt-in. |
| [`pixelops`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/pixelops) | Scale, rotate, convert and fill pixel buffers, on the ESP32-P4's Pixel Processing Accelerator or in portable C elsewhere. |
| [`tsmux`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/tsmux) | MPEG-TS and HLS segments from H.264. |
| [`usbhost`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/usbhost) | The USB host port and isochronous streams that `usb.core` and the `usb.host.*` packages are built on (ESP32-S2, S3 and P4, and the Arduino GIGA R1's USB-A port without isochronous streams). |

## C modules from their own repositories

Each is cloned at the release commit in `DEPENDENCIES.lock` when
`modules/<name>` is missing, or linked from a sibling checkout.

| Module | What it is |
|---|---|
| [`gifio`](https://github.com/PyDevices/gifio) | Play and write animated GIFs, RGB565 in and out, with CircuitPython's `gifio` classes. |
| [`picotts`](https://github.com/PyDevices/picotts) | Text to speech on the SVOX Pico engine, with the API of Adafruit's `adafruit_picotts`. Opt-in, and it needs PSRAM. |
| [`pngio`](https://github.com/PyDevices/pngio) | PNG encode and decode, RGB565 in and out. |
| [`pymunk`](https://github.com/PyDevices/pymunk) | 2D rigid-body physics on Chipmunk2D, with desktop pymunk's API. Opt-in. |
| [`qrio`](https://github.com/PyDevices/qrio) | Find QR codes in a camera picture, with CircuitPython's `qrio` API. MicroPython builds only: CircuitPython has its own. |
| [`svgio`](https://github.com/PyDevices/svgio) | SVG decode at any size, RGB565 with alpha, and an LVGL image decoder. |
| [`ttfio`](https://github.com/PyDevices/ttfio) | TrueType glyphs drawn from a font where it lies, frozen in flash or loaded, with no heap use per glyph. |

## Other modules from other repositories

| Module | Where it comes from |
|---|---|
| `audiodsp`, `pygraphics`, `ulab` | Cloned at the commit in `DEPENDENCIES.lock` when `modules/<name>` is missing, or linked from a sibling checkout. |
| `lvgl` | [omnipython-lvgl](https://github.com/PyDevices/omnipython-lvgl), fetched at the commit in `DEPENDENCIES.lock` into `modules/.omnipython-lvgl`, or linked from a sibling checkout. A build compiles its `ports/micropython` or `ports/circuitpython`, whichever the interpreter is, and `all` includes it. |
| `omnipython`, `palettes`, `pdwidgets`, `icons`, `audioinstruments`, `audioeffects` | Manifests here that require the Python packages from omnipython-lib. `audiocomponents` is the old name for the last two together and still builds both. `omnipython` also freezes `midiports` (MIDI over UART, USB and Bluetooth LE) when the build's `--flash` is 8 MB or more; a smaller image leaves it out, and the board installs it with `omip`. A variant's manifest can include `icons` with `deflate=True`, through `modules/manifest.py`'s `module_options`, to freeze its font deflated, in about half the flash, and inflate it into RAM at import; the Audio Kit's does. |
| `micropython-lib` | MicroPython's own upstream packages, frozen from the checkout the MicroPython tree carries. |
| `audiovorbis` | [Ogg Vorbis files](https://github.com/PyDevices/audiodsp/blob/main/docs/guides/decode-vorbis.md), part of audiodsp. Opt-in on ESP32 boards, which can [install it](../guides/choose-modules.md) instead; every other port builds it in. |
| `tflite`, `vision` | [esp-vision's modules](../guides/use-esp-vision-modules.md), opt-in: `all` leaves them out, except `tflite` on the unix and windows ports. |

On dual-core ESP32 builds with `audiovorbis` built in, `audioif` supplies the
background Ogg Vorbis worker for `audiopump.Decode`. Add `audiovorbis` to
`--modules` to enable it. The worker runs on the core opposite the interpreter.
The `core` argument to `audiopump.spawn()` selects the pump's core.

[`modules/all`](https://github.com/PyDevices/omnipython-builds/tree/main/modules/all) is not a module but the rule behind `all`: every module beside it
except those with an `OPT_IN` file: `audiovorbis`, `btclassic`, `openthread`, `pdwidgets`, `picotts`, `tflite` and `vision`. On the unix and windows ports, `all` takes `tflite` as well.

## Which modules build on CircuitPython

`--modules` takes the same names on CircuitPython, `all` included. A module
that doesn't build there yet has a `MICROPYTHON_ONLY` file whose first line
says why, and a CircuitPython build leaves it out and prints that line. So does
a module the port already builds in itself, such as `ulab` on unix and windows.
Once a module builds on CircuitPython, deleting its `MICROPYTHON_ONLY` file
puts it in every CircuitPython build that names it or `all`. Any other module
that fails to build fails the build.

The table says where each one builds. "Unix" is CircuitPython's unix port,
built and imported in
[`circuitpython.yml`](https://github.com/PyDevices/omnipython-builds/blob/main/.github/workflows/circuitpython.yml),
and the windows port builds the same set, run in
[`circuitpython-windows.yml`](https://github.com/PyDevices/omnipython-builds/blob/main/.github/workflows/circuitpython-windows.yml);
"boards" are the five CircuitPython cells of
[`release-firmware.yml`](https://github.com/PyDevices/omnipython-builds/blob/main/.github/workflows/release-firmware.yml).

| Module | Unix | Boards | Notes |
|---|---|---|---|
| pygraphics | yes | all five | |
| audiodsp | yes | the four ESP32 cells | The modules CircuitPython lacks, `audiograph` and `audiopump.Ring` (Python-made audio that `audiobusio.I2SOut` plays) among them; its audiocore, synthio and the rest stay CircuitPython's. With all of it, a LilyGO T-Embed S3 build fits that board's 2 MB app slot only with `CIRCUITPY_ULAB=0` on the make line. |
| audiovorbis | yes | the four ESP32 cells | `audiodsp` builds it in, so naming it adds nothing. `MICROPYTHON_ONLY`. |
| displayif | yes (`_sdl2`, SDL2 linked in statically on windows) | no, on purpose | Boards have CircuitPython's own `displayio` and display buses. `omnipython`'s `SDLDisplay` runs on top of `_sdl2`. |
| pngio | yes | all five | Decodes with CircuitPython's older uzlib. |
| svgio | yes | all five | |
| tsmux | yes | all five | |
| ttfio | yes | no | Checked in `pinned-modules.yml` with the `icons` package frozen beside it: on the unix port, and built for the ESP32-S3-Touch-LCD-4.3. Not named in the board cells yet. It draws glyph masks; it is not a `fontio` font for displayio yet. |
| pixelops | yes (software) | ESP32-P4 | The hardware path on the P4. |
| jpegio | yes | ESP32-P4 | Adds only the encoder's C API: CircuitPython has its own `jpegio` decoder. |
| cameraio | yes (`available()` is False) | ESP32-P4 | |
| gifio | no | no | `MICROPYTHON_ONLY`. CircuitPython has its own `gifio`, which this module gives MicroPython. |
| mdns | yes | no, on purpose | CircuitPython's boards have an `mdns` of their own; its unix port has none. |
| offheap | yes | the ESP32 cells | Not on the RP2040: CircuitPython gives all its RAM to the garbage collector there. |
| usbhost | yes, as `_usbhost`, with no host engine | ESP32-P4 | The host engine runs on ESP-IDF's USB host library, which from ESP-IDF 6 is Espressif's `usb` component: [`build.py`](https://github.com/PyDevices/omnipython-builds/blob/main/build.py) fetches it at the version `DEPENDENCIES.lock` pins. The P4's boards leave its high-speed controller to us. Tethering is left out until the port has a network. The S3's one controller is CircuitPython's drive and REPL, so it gets the module without the engine. On the RP2040 and i.MX, CircuitPython's own `usb.core` is the host. |
| audioif | no | no | `MICROPYTHON_ONLY`. Links against audiodsp's audio pump and `cp_compat`, which audiodsp's CircuitPython glue doesn't build. It isn't needed there: audioif gives MicroPython the `audiobusio` and `audioi2sin` that CircuitPython boards already have. |
| ulab | CircuitPython's own | CircuitPython's own | Left out on unix and windows, whose ports build in their own. |
| castio | builds, with nothing to import: it is the ESP32-P4's | ESP32-P4, with no network | Talks to lwIP directly, the lwIP under CircuitPython's own `socketpool`. CircuitPython's P4 port has no network until it drives the boards' ESP32-C6, so castio is built without one and `start()` says so. Name tsmux, h264enc and pixelops with it. |
| h264enc | builds, with nothing to import: it is the ESP32-P4's encoder | ESP32-P4 | Espressif's `esp_h264`, which CircuitPython's port, built with the component manager off, can't fetch itself, is pinned in `DEPENDENCIES.lock` and fetched by [`build.py`](https://github.com/PyDevices/omnipython-builds/blob/main/build.py). Name pixelops with it. |
| picotts | no | no, on purpose | CircuitPython has Adafruit's `adafruit_picotts`, the same engine and API as a native `.mpy`. |
| btclassic | no | no | MicroPython only for now. |
| tflite, vision | no | no, on purpose | esp-vision's modules, for MicroPython only. |
| lvgl | yes | all five | One name for both interpreters: a CircuitPython build compiles omnipython-lvgl's `ports/circuitpython`. A board build needs `CIRCUITPY_GIFIO=0`, since LVGL links its own AnimatedGIF decoder; our boards set it. |
| micropython-lib | no | no | `MICROPYTHON_ONLY`: MicroPython's own upstream packages. |
| audioinstruments, audioeffects, icons | frozen | not named in the board cells yet | Python only. |
| omnipython, palettes, pdwidgets | frozen | frozen | Python only; `pdwidgets` is frozen only when named, since `all` leaves it out. On unix, omnipython also freezes its desktop files (the boards drop them), and pdwidgets and palettes with it: together their names pass CircuitPython's 64 KB frozen-string pool, so [`build.py`](https://github.com/PyDevices/omnipython-builds/blob/main/build.py) builds the unix port with four-byte qstr offsets (patches 0001 and 0010). Boards keep two-byte offsets. |

What is planned for the rest is in the [roadmap](https://github.com/PyDevices/omnipython-builds/blob/main/ROADMAP.md).
