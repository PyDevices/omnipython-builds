# Boards and variants

## Boards we build for

Use these board and variant arguments with `build.py`. Add `--modules` to
choose which modules to build:

| Board | Command |
|---|---|
| Waveshare ESP32-P4-WIFI6-DEV-KIT, USB device on a USB-C wired to header P6 | `--port esp32 --board ESP32_GENERIC_P4 --variant WIFI6_DEV_KIT --flash 16MB` |
| Waveshare ESP32-P4-WIFI6-DEV-KIT, USB device on its USB-C marked "USB" | `--port esp32 --board ESP32_GENERIC_P4 --variant WIFI6_DEV_KIT_H2 --flash 16MB`; the released image is built with `--modules all,btclassic,openthread,tflite,vision,picotts,pdwidgets`, so the wake-word and object-detection programs run on it, in a 9,920 KB area shared by the app and ROMFS that leaves a 6,400 KB filesystem at 0x9c0000. That's 576 KB smaller than the 6,976 KB at 0x930000 of earlier sets, so copy your files off before you update from one: the board comes up with an empty filesystem |
| Waveshare ESP32-P4-WIFI6, the Pico-sized board, USB device on header pins 19 (D-) and 20 (D+) | `--port esp32 --board ESP32_GENERIC_P4 --variant WIFI6_DEV_KIT_H2 --flash 16MB`; the release's DEV-KIT image runs on it (it reads its PSRAM at boot). Write the whole image at 0x2000 as on the DEV-KIT: its filesystem takes the rest of the chip, 22,784 KB at 0x9c0000 on this board's 32 MB, not the 6,400 KB the release table gives for 16 MB. Updating from a set that kept it at 0x930000 moves it, so copy your files off first |
| Waveshare ESP32-P4-WIFI6-Touch-LCD-4B | `--port esp32 --board ESP32_GENERIC_P4 --variant PRE_REV3_C6_WIFI --flash 32MB`; use the `esp32-p4-wifi6-touch-lcd-4b` board config. Release builds carry `--modules all,btclassic,openthread,tflite,vision,picotts,pdwidgets`, with 9,920 KB shared by the app and ROMFS. They keep a 22,784 KB filesystem at 0x9c0000. Earlier sets kept 23,360 KB at 0x930000, so copy your files off before you update from one: the board comes up with an empty filesystem |
| Espressif ESP32-P4X-EYE | `--port esp32 --board ESP32_GENERIC_P4 --variant P4X_EYE --flash 16MB`; the camera, the H.264 encoder and the detectors come with `--modules all,btclassic,openthread,tflite,vision,picotts,pdwidgets`, which is the image every release carries. Its filesystem is 6,400 KB at 0x9c0000; earlier sets kept 6,976 KB at 0x930000, so copy your files off before you update from one |
| Waveshare ESP32-S31-Touch-LCD-4.3C | `--port esp32 --board ESP32_GENERIC_S31 --variant LCD_4_3C --flash 16MB`; [built on ESP-IDF 6.1](#the-esp32-s31), with no USB device yet |
| Waveshare ESP32-S31-Zero | `--port esp32 --board ESP32_GENERIC_S31 --variant ZERO --flash 32MB`; [built on ESP-IDF 6.1](#the-esp32-s31), REPL on its USB-C through the chip's USB Serial/JTAG |
| Waveshare ESP32-S3-Touch-LCD-7 | `--port esp32 --board ESP32_GENERIC_S3 --variant LCD_7 --flash 8MB`, or [build stock MicroPython](../guides/build-for-a-board.md#build-stock-micropython-for-an-esp32-s3-product) |
| Waveshare ESP32-S3-Touch-LCD-4.3 | `--port esp32 --board ESP32_GENERIC_S3 --variant LCD_4_3 --flash 8MB`, or [build stock MicroPython](../guides/build-for-a-board.md#build-stock-micropython-for-an-esp32-s3-product) |
| LilyGO T-Embed S3 | `--port esp32 --board ESP32_GENERIC_S3 --variant T_EMBED --flash 16MB`, or [build stock MicroPython](../guides/build-for-a-board.md#build-stock-micropython-for-an-esp32-s3-product) |
| Ai-Thinker ESP32-Audio-Kit (ESP32-A1S), CPU at 240 MHz, flash and PSRAM at 80 MHz | `--port esp32 --board ESP32_GENERIC --variant AUDIO_KIT --flash 4MB` (write the merged image), or [build stock MicroPython](../guides/build-for-a-board.md#build-stock-micropython-for-the-audio-kit-or-qt-py-esp32-pico) |
| Adafruit Qualia ESP32-S3, LilyGO T-Display-S3, T-HMI, T-RGB and T-Watch S3: S3 boards with octal PSRAM | `--port esp32 --board ESP32_GENERIC_S3 --variant SPIRAM_OCT --flash 16MB`; every release carries this image |
| WT32-SC01 Plus, Unexpected Maker FeatherS3 and other S3 boards with quad PSRAM and 16 MB of flash | `--port esp32 --board ESP32_GENERIC_S3 --flash 16MB`; every release carries this image |
| Adafruit QT Py ESP32-S3 that has 2 MB of PSRAM and other S3 boards with quad PSRAM and 8 MB of flash | `--port esp32 --board ESP32_GENERIC_S3 --flash 8MB`; every release carries this image, and a board with more flash runs it too |
| An S3 board with no PSRAM, such as the QT Py ESP32-S3 that has none | `--port esp32 --board ESP32_GENERIC_S3 --variant NO_PSRAM --flash 8MB --modules omnipython,displayif,pygraphics,pngio,palettes,ttfio,icons,svgio,mdns,jpegio,gifio,ulab`; every release carries this image |
| Adafruit QT Py ESP32 Pico (8 MB flash, 2 MB PSRAM), CPU at 240 MHz, flash and PSRAM at 80 MHz | `--port esp32 --board ESP32_GENERIC --variant QTPY_PICO --flash 8MB` (write the merged image), or [build stock MicroPython](../guides/build-for-a-board.md#build-stock-micropython-for-the-audio-kit-or-qt-py-esp32-pico) |
| Seeed Studio XIAO ESP32C5 (8 MB flash, 8 MB PSRAM) | `--port esp32 --board SEEED_XIAO_ESP32C5 --flash 8MB`; the app and ROMFS share 5,888 KB and leave a 2,240 KB filesystem at 0x5d0000. Write `firmware.bin` at 0x2000, where the C5's bootloader goes |
| Raspberry Pi Pico (RP2040) | `--port rp2 --board RPI_PICO` (not `--modules all`: [it doesn't fit](../guides/fit-firmware-on-a-small-flash.md)) |
| Raspberry Pi Pico 2 (RP2350) | `--port rp2 --board RPI_PICO2` |
| Pimoroni Pico Plus 2 W (16 MB flash, 8 MB PSRAM, 48 GPIOs) | `--port rp2 --board RPI_PICO2_W --variant PIMORONI_PICO_PLUS2_W`; the merged UF2 carries its [Python ROMFS](../guides/run-packages-from-romfs.md) and keeps an 11,328 KB filesystem at `0x4f0000` |
| Arduino GIGA R1 WiFi | `--port stm32 --board ARDUINO_GIGA` (past 1,280 KB it [takes the M4 core's flash](../guides/fit-firmware-on-a-small-flash.md)) |
| Arduino GIGA R1 WiFi, playing through its headphone jack ([`audioio.AudioOut`](https://github.com/PyDevices/omnipython-builds/blob/main/modules/audioif/README.md#audioioaudioout--the-same-output-on-a-dac)) | `--port stm32 --board ARDUINO_GIGA --modules audiodsp,audioif` |
| Arduino GIGA R1 WiFi with the GIGA Display Shield | `--port stm32 --board ARDUINO_GIGA --variant DISPLAY_SHIELD --modules displayif,lvgl` ([three images to flash](../guides/flash-a-board.md#stm32-arduino-giga-r1-wifi)), or [build stock MicroPython](../guides/build-for-a-board.md#build-stock-micropython-for-the-arduino-giga-display-shield) |

The MicroPython ESP32 release images for boards with PSRAM load their Python libraries from
[ROMFS](../guides/run-packages-from-romfs.md). Use the merged `firmware.bin`
for updates so the app, partition table and libraries are written together.

Every ESP32 board here runs its CPU at the chip's rated clock (240 MHz on an
ESP32, S3 or C5; 400 on a P4 of revision 3 or later, 360 before that; 320 on an
S31), and its
flash and PSRAM at the fastest clock its chips are rated for: 80 MHz or more,
except the flash of a P4 image for revisions before 3, which ESP-IDF holds to
40 MHz. [Add a board variant](../guides/add-a-board-variant.md#an-esp32-board)
says how a new board does the same.

Every rp2 board runs its CPU at the chip's rated clock too: 200 MHz on an
RP2040, where the SDK's default is 125, and 150 on an RP2350.

Our ESP32-S3 builds keep the TLS library in PSRAM, and on an S3 without it,
Wi-Fi can't join a WPA2 network. Most S3 boards have PSRAM. For one that
doesn't, build the `NO_PSRAM` variant, which keeps TLS in internal RAM. It
leaves out LVGL and the other modules that want megabytes of heap, so name the
modules you need.

Adafruit sells the QT Py ESP32-S3 with and without PSRAM, and the two need
different images. To tell which you have, plug the board in and run
`esptool chip-id`: a board with PSRAM has an `Embedded PSRAM` entry on its
Features line, and one without has none. With it, take the quad-PSRAM image
(`ESP32_GENERIC_S3`, no variant); without it, the `NO_PSRAM` image. The
quad-PSRAM image boots on a board with none, but the board can't join a WPA2
network.

For a board that isn't listed, see [Build for a board](../guides/build-for-a-board.md#a-board-that-isnt-in-the-table).

## Generic ESP32-P4

Use `--port esp32 --board ESP32_GENERIC_P4` and choose the companion
radio and chip revision below. Use `--flash 16MB` for the generic release
layout, or `--flash 32MB` for the Touch-LCD-4B layout in the board table.
Install the board config for your display and peripherals. For the P4 ETH,
use the base image with `esp32-p4-eth` for a headless board or
`esp32-p4-eth_lcdwiki-5in-dsi` for the LCDWiki 5-DSI-A display. The LCDWiki
configuration passed Home, Ethernet and display placement on a revision 3.2
board. Install the headless package from the untested index:

```python
import omip
omip.install("esp32-p4-eth", index="https://lib.omnipython.org/untested")
```

With no saved USB setting, the generic image starts on the high-speed USB
device controller. The ETH board configs leave the saved route alone. The
bench test of full-speed route persistence used the base image with a local
runtime overlay containing the NVS writer and an ETH board config that
explicitly selected `full-phy0`. Loading that config saved mode 2, which
persisted across a hardware reset. The stock image and board packages do
not apply that selection. Full-speed USB enumeration remains unverified.

| Companion radio | Revision 3 or later | Before revision 3 |
|---|---|---|
| None | Omit `--variant` | `PRE_REV3` |
| ESP32-C5 | `C5_WIFI` | `PRE_REV3_C5_WIFI` |
| ESP32-C6 | `C6_WIFI` | `PRE_REV3_C6_WIFI` |

The ESP32-C5 variants and `PRE_REV3` have no matching bench hardware.
Use the board-specific commands above for the DEV-KIT, Pico-sized board
and P4X-EYE until their USB and radio configurations are verified on the
generic build.

For the P4 Panel, use `PRE_REV3_C6_WIFI`. The Panel entry and its page link
are unchanged, and previously published assets keep their filenames. Using
an older Panel filename as a board selector against a catalog that contains
only the renamed images requires an mcuctl release that understands manifest
asset aliases.

## The ESP32-S31

The S31 builds on ESP-IDF 6.1, while every other ESP32 board stays on the
ESP-IDF in [`DEPENDENCIES.lock`](https://github.com/PyDevices/omnipython-builds/blob/main/DEPENDENCIES.lock).
MicroPython's support for the chip is still an open pull request upstream, so
`build_mp.py` builds an S31 in its own tree, `micropython-s31/`: the same
MicroPython commit as every other board, our patches, and then the upstream
pull request's changes from
[`patches/micropython-s31/`](https://github.com/PyDevices/omnipython-builds/tree/main/patches/micropython-s31).
It fetches ESP-IDF 6.1 itself on the first S31 build.

`--modules all` builds whole on the S31, with one thing missing: `machine.USBDevice`
and the USB network and audio devices need a newer TinyUSB than ESP-IDF 6.1's
S31 support carries, so the USB device is off on every S31 build for now.

`machine.ADC` works on GPIO42-57, the only pins with an ADC on the S31.
The input range is 0 to 2 V, the only one the chip has, so the only
attenuation is `ADC.ATTN_0DB`. `read()` and `read_u16()` give 0 at 0 V and
full scale from 2 V up. All three go through ESP-IDF's line-fitting
calibration, which uses the chip's eFuse values, or the nominal line on a
chip without them.

## Variants

Our variants, in [`variants/`](https://github.com/PyDevices/omnipython-builds/tree/main/variants).

| Port | Variant | What it is |
|---|---|---|
| unix | `omnipython` | Upstream's standard variant plus `os.dupterm`, freezing the modules you named and the desktop board config. |
| unix | `vst3-engine` | The interpreter inside the micropython-vst3 plug-in: no sockets, no SSL, no FFI. |
| windows | `omnipython` | The same as unix `omnipython`, `os.dupterm`, `_thread` and `framebuf` included, with the Windows display and audio backends (`displaydev.windisplay`, `audiodev.win_audio`). Threads need Windows 8 or later. |
| windows | `vst3-engine` | The same as unix `vst3-engine`. |
| webassembly | `omnipython` | The browser runtime, with the `wasmbridge` module and a Fetch-backed `requests`. |
| esp32 | `ESP32_GENERIC` `AUDIO_KIT` | The ESP32 Audio Kit: upstream's PSRAM variant with flash and PSRAM at 80 MHz, which keeps Bluetooth call audio whole while a program is busy, and the CPU at 240 MHz, which lets a 48 kHz synth run with its reverb. Its Python libraries run [from ROMFS](../guides/run-packages-from-romfs.md), with only the boot files frozen, and the merged `firmware.bin` writes both. It is the one build that carries app libraries: the parts of applibs and spectrum that Home and Bluetooth Receiver import, because as files they and the app don't fit on its filesystem. Its release image carries `jpegio`'s decoder, which Bluetooth Receiver decodes the phone's cover art with, and leaves `JpegEncoder` out (`JPEGIO_ENCODER` off in the variant's CMake). It leaves `ttfio` and `icons` out, so Bluetooth Receiver and Home draw LVGL's own symbols; name `ttfio,icons` in `--modules` for the icons font, about 58 KB more. To make room it also leaves out svgio, hmilink, medialink, avmp4mux, usb_hid and LVGL's 24, 32 and 40 px fonts. The app and ROMFS share 3,880 KB, divided to fit each build, and the filesystem is the last 152 KB. [Some older images](../guides/run-packages-from-romfs.md) put it elsewhere, and a board that ran one starts with an empty filesystem. It has no Ethernet MAC, whose RMII pins are the codec's; `network.LAN` drives SPI Ethernet chips. |
| esp32 | `ESP32_GENERIC_S3` `NO_PSRAM` | An S3 with no PSRAM: upstream's generic build without its PSRAM settings, TLS in internal RAM, and the caches and Wi-Fi buffers at sizes internal RAM can spare. |
| esp32 | `ESP32_GENERIC_S3` `LCD_4_3`, `LCD_7`, `T_EMBED` | The S3 boards in the table above. |
| esp32 | `ESP32_GENERIC_S31` `LCD_4_3C`, `ZERO` | The S31 boards in the table above. `ZERO` puts the REPL on the chip's USB Serial/JTAG and reads 32 MB of flash. |
| esp32 | `ESP32_GENERIC_P4` `WIFI6_DEV_KIT`, `WIFI6_DEV_KIT_H2` | The P4 DEV-KIT, with the USB device on the two different connectors in the table above. The Pico-sized ESP32-P4-WIFI6 has the same C6 wiring, and `WIFI6_DEV_KIT_H2` puts its USB device on header pins 19 and 20. |
| esp32 | `ESP32_GENERIC_P4` `P4X_EYE` | The ESP32-P4X-EYE: `C6_WIFI` with ESP-Hosted on the pins its C6 uses, the USB device on the port marked "USB 2.0" and the REPL on "Debug", and space for the camera and vision modules. |
| esp32 | `ESP32_GENERIC` `QTPY_PICO` | The QT Py ESP32 Pico: upstream's PSRAM variant with flash and PSRAM at 80 MHz, which keeps Bluetooth audio from falling behind, and the CPU at 240 MHz. |
| rp2 | `RPI_PICO2_W` `PIMORONI_PICO_PLUS2_W` | The Pimoroni Pico Plus 2 W. |
| stm32 | `ARDUINO_GIGA` `DISPLAY_SHIELD` | The GIGA R1 WiFi with room for LVGL and the shield's MIPI DSI panel: the Wi-Fi and Bluetooth firmware moved to QSPI flash as a second image, its Python modules in a ROMFS image instead of frozen, Bluetooth LE through NimBLE, a one-dimensional ulab with numpy's array core and elementwise maths only ([what's out](https://github.com/PyDevices/omnipython-builds/blob/main/variants/stm32/ARDUINO_GIGA/DISPLAY_SHIELD/ulab_config.h)), LVGL's 40 px font left out, and USB through TinyUSB: `machine.USBDevice` on the USB-C port and a USB host on the USB-A port, where bus-powered devices that draw more than about 500 mA may not run; use a powered hub. |

The esp32 [`variants/esp32/`](https://github.com/PyDevices/omnipython-builds/tree/main/variants/esp32) folder also holds the `sdkconfig` fragments and
partition table every esp32 or every chip gets:
[Add a board variant](../guides/add-a-board-variant.md) says how they combine.

## CircuitPython boards

With `--interpreter circuitpython`, boards are CircuitPython's own. These are
ours, in [`boards/circuitpython/`](https://github.com/PyDevices/omnipython-builds/tree/main/boards/circuitpython), for boards CircuitPython has no definition for:

| Board | What it is |
|---|---|
| `feather_rp2040_lvgl` | A Feather RP2040 with room for LVGL. |
| `waveshare_esp32s3_touch_lcd_7` | The 800x480 panel as `board.DISPLAY`, one 5.5 MB app slot that holds audioinstruments and audioeffects; CIRCUITPY is now 2,496 KB at 0x590000, so copy your files off before you first flash one. |
| `waveshare_esp32s3_touch_lcd_43` | The same 800x480 panel as `board.DISPLAY` and one 5.5 MB app slot, like the LCD-7, and the same smaller CIRCUITPY. |
| `adafruit_qualia_s3_rgb666_single_app` | The Adafruit Qualia ESP32-S3 for RGB666 displays with one 6 MB app slot and no UF2 bootloader, so LVGL and the audio packages fit; flash it with esptool. CIRCUITPY is now 10,176 KB at 0x610000, so copy your files off before you first flash one. |
| `lilygo_twatch_s3_single_app` | The T-Watch S3 with one 6 MB app slot, so LVGL and the audio packages fit, and the Qualia's 10,176 KB CIRCUITPY. |
| `lilygo_thmi_single_app` | The LilyGO T-HMI with the T-Watch S3's layout: one 6 MB app slot and a 10,176 KB CIRCUITPY. It names every GPIO, as CircuitPython's generic ESP32-S3 boards do; the board config sets up the panel and touch. |
| `wt32_sc01_plus_single_app` | The WT32-SC01 Plus with the same layout and 2 MB of quad PSRAM, its GPIOs named the same way. |
| `waveshare_esp32p4_wifi6_dev_kit` | A revision 3 chip, console on USB Serial/JTAG, one 6 MB app slot. `wifi`, `socketpool` and `ssl` go through the ESP32-C6 over ESP-Hosted. |
| `waveshare_esp32p4_wifi6_touch_lcd_4b` | Revision 1, console on the CH343 UART, one 6 MB app slot. Its panel isn't set up. `wifi`, `socketpool` and `ssl` go through the ESP32-C6 over ESP-Hosted, with the C6 firmware the board ships with; `wifi.radio.version` is `None` on that firmware, which doesn't report its version. |

On these espressif boards, `espidf.heap_caps_get_free_size()`,
`heap_caps_get_largest_free_block()` and `heap_caps_get_total_size()` take a
capabilities argument, and `heap_caps_get_minimum_free_size()` reads the lowest
free there has been since the board started.
`espidf.heap_caps_get_free_size(espidf.MALLOC_CAP_INTERNAL)` is the chip's own
RAM, apart from PSRAM. Wi-Fi, TLS and the hardware crypto engines take their
memory from there, so when a network call raises `MemoryError` while
`gc.mem_free()` shows megabytes free, read that number.
