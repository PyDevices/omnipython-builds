# Run your own packages from ROMFS

On a board with ROMFS, you can compile packages on your computer and write
them to the partition. MicroPython reads bytecode directly from flash. Native
and Viper functions in a ROMFS module load their machine code into RAM.

The MicroPython ESP32 releases for boards with PSRAM ship their Python
libraries in ROMFS. The image for an ESP32-S3 without PSRAM freezes them into
the app instead, because a library uses about twice the RAM when it's imported
from ROMFS. Flash the merged `omnipython-<version>-<product>.bin` to write the
app, partition table and matching ROMFS together. An app-only update or `idf.py flash` can leave the board
with missing or older libraries. The [flash guide](flash-a-board.md#esp32)
shows where to write the merged image.

The app and ROMFS share the old app partition's space. Updates from a release
with the same writable filesystem layout keep your files. Check the Filesystem
column in the release notes before updating from an older release or a custom
build.

The Audio Kit's writable filesystem is 152 KB at `0x3DA000`, and a board that
already has it there keeps its files. The images in `staged-0.8.3.dev5-20261203`
and `staged-final-20261204` put it at `0x3E0000` instead, and so can an image
you built yourself. Coming from one of those, the filesystem starts empty, so
copy your files off the board first.

The Pimoroni Pico Plus 2 W ships its Python libraries in ROMFS. Copy the
[merged UF2](flash-a-board.md#rp2) to the BOOTSEL drive to update the app and
its libraries together. The writable filesystem is 11,328 KB at flash offset
`0x4f0000`. The Pico, Pico 2 and RP2040 release builds keep their libraries
frozen to reduce the RAM used by imports.

The Arduino GIGA R1 also ships its Python libraries in ROMFS. It writes the
ROMFS separately when you [flash the board](flash-a-board.md#stm32-arduino-giga-r1-wifi).

## Check the board has one

```python
import vfs
print(vfs.rom_ioctl(1))   # how many ROMFS partitions: 1
```

An `AttributeError` means the firmware was built without ROMFS, and 0 means it
has no partition for one. For a board of your own, see
[add a ROMFS partition](#add-a-romfs-partition-to-a-custom-esp32-variant) below.

## Lay out your files

Make a folder that looks the way the files should import. At boot the board
mounts the partition at `/rom` and puts `/rom` and `/rom/lib` on `sys.path`,
after the frozen modules and before `/lib`:

```text
romfs/
  lib/
    datetime.py
    greenhouse/
      __init__.py
      schedule.py
```

## Compile and deploy

Install `mpremote` and `mpy-cross` on your computer, then deploy the folder:

```bash
pip install mpremote mpy-cross
mpremote connect /dev/ttyUSB0 romfs deploy romfs
```

`romfs deploy` compiles each `.py` to `.mpy` with `mpy-cross`, builds the image,
writes it to the partition and resets the board. The image must fit the
partition: `mpremote romfs query` shows its size. `mpremote romfs build romfs
-o greenhouse.romfs` writes the image to a file instead, and deploying it later
skips the compile.

Use an `mpy-cross` whose bytecode version matches the firmware's. Any release
from 1.23 on writes version 6, which MicroPython 1.23 and later read; a
mismatch fails at import with `ValueError: incompatible .mpy file`.

## Import it

```python
import greenhouse, datetime
print(greenhouse.__file__)   # /rom/lib/greenhouse/__init__.mpy
```

Deploying replaces the whole partition. If the firmware ships libraries in ROMFS, start with
the build's `romfs/` directory or unzip the release's `romfs-files.zip` into
your deploy folder so the firmware keeps its libraries. Add your files beside
those libraries or in the folder's `lib/` directory. A file of
the same name in `/lib` loses to the one in `/rom/lib`: delete it from `/lib`,
or deploy without it.

## What it saves

On an ESP32 Audio Kit with a ROMFS partition, importing `datetime` from micropython-lib (23 KB of Python)
and a two-module package took this much of the heap:

| From | Heap taken | Import time |
|---|---|---|
| `.py` in `/lib` | 25,776 bytes | 567 ms |
| `.mpy` in `/lib` | 15,936 bytes | 113 ms |
| `.mpy` in ROMFS | 8,400 bytes | 36 ms |

MicroPython still allocates module objects and the data they create at import.
ROMFS lets it read the bytecode and eligible constants in place.

## Add a ROMFS partition to a custom ESP32 variant

Build with the board, variant and flash size of a release image to get its
ROMFS layout automatically. For another ESP32 target, enable ROMFS in the
variant's `mpconfigvariant.cmake`:

```cmake
list(APPEND MICROPY_DEF_BOARD MICROPY_VFS_ROM=1)
```

and give its partition table a `romfs` row of subtype `0x8f` between the app
and the filesystem:

```text
romfs,    data, 0x8f,    0x3D6000, 0x4000,
```

Take the space from the app partition to keep the writable filesystem at the
same address. To ship the firmware's own Python in ROMFS, end the variant's
manifest by including `modules/romfs_manifest.py`. Keep `_boot.py`,
`flashbdev.py` and `inisetup.py` frozen so the board can mount or format its
writable filesystem even if ROMFS fails to mount. Use `keep_if_frozen` for
`_omip_left_out.py` so the installer can find it when the build carries partial
packages. The ESP32 build sizes the app and ROMFS within the range
those two partitions occupy in the variant's table, then includes the ROMFS
in `firmware.bin`. [Add a board variant](add-a-board-variant.md) covers the
variant files.
