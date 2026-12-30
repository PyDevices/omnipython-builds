# Build for a board

Find yours in [the boards table](../reference/boards.md), which gives the
`--port`, `--board`, `--variant` and `--flash` to use, and add `--modules`:

```bash
./build.py --port esp32 --board ESP32_GENERIC_P4 --variant C6_WIFI \
    --flash 16MB --modules displayif,pygraphics,/home/you/earful
```

You name the modules you want: ours by short name, anything else by its path,
or `all`. [Choose modules](choose-modules.md) says what each name brings. Leave
out `--port` and the script asks for port, board, variant, flash size and
modules.

Output lands in `builds/<port>/[<board>/]<variant>/`, beside
`omnipython-build.json`, a record of every module's commit. With no
`--variant`, that last directory is `default` on esp32 and rp2, and `standard`
on the desktop ports. [Flash a board](flash-a-board.md) says where
`firmware.bin` goes.

For the ESP32-P4X-EYE, use the generic C6 build command above with
`--modules all,vision` for camera capture, H.264 encoding and detection.
Install the [runtime board config](../reference/boards.md#generic-esp32-p4)
for the C6 wiring and onboard peripherals.

## Build stock MicroPython for an ESP32-P4 product

Set up ESP-IDF and `mpy-cross` as for a stock ESP32 build. From MicroPython's
`ports/esp32` directory, run the command for your board.

```bash
# Waveshare ESP32-P4-WIFI6-DEV-KIT
make BOARD_DIR=/path/to/omnipython-builds/boards/micropython/esp32/WAVESHARE_ESP32_P4_WIFI6_DEV_KIT
# Waveshare ESP32-P4-WIFI6-Touch-LCD-4B with a pre-revision-3 chip
make BOARD_DIR=/path/to/omnipython-builds/boards/micropython/esp32/WAVESHARE_ESP32_P4_WIFI6_TOUCH_LCD_4B_PRE_REV3
```

Open the UART console on the DEV-KIT or Touch-LCD-4B. Back up your files
before you switch images.
Stock MicroPython starts the filesystem at `0x200000`. The OmniPython releases
start it at `0x9c0000`.

## Build stock MicroPython for an ESP32-S3 product

Set up ESP-IDF and `mpy-cross` as for a stock ESP32 build. From MicroPython's
`ports/esp32` directory, run the command for your board:

```bash
# Waveshare ESP32-S3-Touch-LCD-7
make BOARD_DIR=/path/to/omnipython-builds/boards/micropython/esp32/WAVESHARE_ESP32_S3_TOUCH_LCD_7
# Waveshare ESP32-S3-Touch-LCD-4.3
make BOARD_DIR=/path/to/omnipython-builds/boards/micropython/esp32/WAVESHARE_ESP32_S3_TOUCH_LCD_4_3
# LilyGO T-Embed S3
make BOARD_DIR=/path/to/omnipython-builds/boards/micropython/esp32/LILYGO_T_EMBED_S3
```

Back up your files before switching from an OmniPython release image.
Stock MicroPython puts the filesystem at `0x200000` on all three boards.
The OmniPython releases put it at `0x5c0000` on the Waveshare boards (earlier
releases put it at `0x5e0000`) and `0x8a0000` on the T-Embed S3.

## Build stock MicroPython for the Audio Kit or QT Py ESP32 Pico

Set up ESP-IDF and `mpy-cross` as for a stock ESP32 build. From MicroPython's
`ports/esp32` directory, run the command for your board:

```bash
# Ai-Thinker ESP32-Audio-Kit
make BOARD_DIR=/path/to/omnipython-builds/boards/micropython/esp32/AI_THINKER_ESP32_AUDIO_KIT
# Adafruit QT Py ESP32 Pico
make BOARD_DIR=/path/to/omnipython-builds/boards/micropython/esp32/ADAFRUIT_QTPY_ESP32_PICO
```

Write the merged `firmware.bin` at `0x1000`. Back up your files before switching
from an OmniPython release image. Stock MicroPython starts its filesystem at
`0x200000` on both boards. The OmniPython releases start it at `0x3da000` on the
Audio Kit and `0x610000` on the QT Py ESP32 Pico.

The Audio Kit's codec uses the RMII pins. The OmniPython variant disables the
Ethernet MAC, while stock MicroPython needs it enabled to build `network.LAN`.

## Build stock MicroPython for the Pimoroni Pico Plus 2 W

Check out MicroPython at the revision in [DEPENDENCIES.lock](../../DEPENDENCIES.lock)
and set up the Arm toolchain for rp2. From the MicroPython checkout, run

```bash
board_dir=/path/to/omnipython-builds/boards/micropython/rp2/PIMORONI_PICO_PLUS2_W
git submodule update --init lib/berkeley-db-1.xx
make -C mpy-cross
make -C ports/rp2 BOARD_DIR="$board_dir" submodules
make -C ports/rp2 BOARD_DIR="$board_dir"
```

The build writes `ports/rp2/build-PIMORONI_PICO_PLUS2_W/firmware.uf2`.
Back up your files before switching from an OmniPython release image.
Stock MicroPython defaults to a 13 MiB filesystem at `0x300000`. To build
with the release's writable boundary at `0x4f0000`, use a fresh build
directory and pass `MICROPY_HW_FLASH_STORAGE_BYTES=11599872` to make.

## Build stock MicroPython for the Arduino GIGA Display Shield

Start in a clean MicroPython checkout at the revision in
[`DEPENDENCIES.lock`](../../DEPENDENCIES.lock). Put the Arm GNU toolchain on
your `PATH` and use an absolute path to the board folder.

```bash
board_dir=/path/to/omnipython-builds/boards/micropython/stm32/ARDUINO_GIGA_DISPLAY_SHIELD
git submodule update --init lib/berkeley-db-1.xx
make -C mpy-cross
make -C ports/stm32 BOARD_DIR="$board_dir" submodules
make -C ports/stm32 BOARD_DIR="$board_dir"
```

The build freezes the stock GIGA packages and puts `firmware0.bin` and
`firmware1.bin` in `ports/stm32/build-ARDUINO_GIGA_DISPLAY_SHIELD/`. The
USB-C port provides the serial REPL.

Before you flash, check the [M4 boot vectors](flash-a-board.md#the-m4-starts-on-its-own)
at `0x08100000`. The stock Make build leaves this check to you. Back up the
installed images. The stock binaries go to `0x90F00000` (radio, alt 1) and
`0x08040000` (M7, alt 0), in that order. Leave the writable filesystem and
ROMFS partitions intact. If your startup scripts import modules from the
OmniPython image, back them up and move `/flash/boot.py` and
`/flash/main.py` aside before starting the stock image. Restore both scripts
when you return to the OmniPython image.

## A board that isn't in the table

A new board usually needs no file at all. Pick the upstream board and variant
that match its chip and PSRAM, and give `--flash` its flash size. Make a
variant of your own only for settings that really are that board's:
[Add a board variant](add-a-board-variant.md).

## When the image doesn't fit

On esp32 and rp2 the build can grow the firmware's share of flash to fit the
image, which moves the filesystem. [Fit firmware on a small flash](fit-firmware-on-a-small-flash.md)
says when that happens and how to stop it.

## When the first link fails

A first link that fails on size, in red, is expected on esp32 and rp2 with
`--modules all`: the build grows the partition and builds again. It, and the
other output that looks wrong and isn't, is in
[Read build warnings](read-build-warnings.md).
