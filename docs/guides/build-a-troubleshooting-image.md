# Build a troubleshooting image with a core dump

Published images leave flash core dumps disabled. To investigate a reset or
hang, add `--coredump` to a standard ESP32 build:

```bash
./build.py --port esp32 --board ESP32_GENERIC_S3 --variant SPIRAM_OCT --flash 8MB --modules all --coredump
```

It builds into its own folder, `builds/esp32/<board>/<variant>-coredump/`, so it
never replaces your standard image.

## Read the dump

After a crash the board keeps the dump in its `coredump` partition across the
reboot. Read it back with `esptool` and `esp-coredump`
(`esp_coredump info_corefile`) against that build's `micropython.elf`. The
decode only matches the ELF of the same commit and options, so build the
troubleshooting image from the commit your board runs.

## Which boards can do it

The dump needs a `coredump` partition. The ESP32-S3 table has one, and so
does the ESP32-S31-Touch-LCD-4.3C's (`ESP32_GENERIC_S31-LCD_4_3C`), where the
slot comes out of the app and ROMFS space, not the filesystem. A standard build leaves
it unused, which is why the filesystem sits where it always did, and a
troubleshooting build uses the same table: you can flash its app image
(`micropython.bin`, at the app offset) onto a board running a standard image
and keep the files on it.

On a board whose table has no such partition, such as the ESP32-P4,
`--coredump` stops with "this board's table has no coredump partition yet"
instead of moving your filesystem.

## Build for ESP32-S3 USB Serial-JTAG

For an ESP32-S3 module with octal PSRAM, the JTAG debug board keeps the UART
REPL and gives USB Serial-JTAG the PHY for debugging and a second REPL.
It enables ELF core dumps to flash with CRC32 and runs the CPU at 240 MHz
and QIO flash and octal PSRAM at 80 MHz.

To build with stock MicroPython, set up ESP-IDF and `mpy-cross`, then run this
from MicroPython's `ports/esp32` directory:

```bash
make BOARD_DIR=/path/to/omnipython-builds/boards/micropython/esp32/ESP32_GENERIC_S3_SPIRAM_OCT_DEBUG
```

The stock build defaults to 4 MiB of flash and reserves 64 KiB for core dumps
at `0x200000`. The filesystem uses the flash from `0x210000` onward.

The existing build command uses the same debug settings:

```bash
./build.py --port esp32 --board ESP32_GENERIC_S3 --variant SPIRAM_OCT_DEBUG --modules ""
```

It starts with the same partition layout from the build driver's shared S3
table. The driver still supports `--flash`, `--keep-fs` and autosizing, which can
move the core dump partition and change where the filesystem starts.
The debug board enables flash core dumps by default. Passing `--coredump` to the
driver still appends the core dump settings last and uses the separate
`SPIRAM_OCT_DEBUG-coredump` output folder.

The driver also applies its shared S3 tuning, including a 1000 Hz FreeRTOS
tick, larger caches, and flash erase suspend. Stock MicroPython uses a
100 Hz tick and smaller caches, with flash erase suspend disabled.
