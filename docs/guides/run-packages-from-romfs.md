# Run your own packages from ROMFS

On a board with ROMFS, you can compile packages on your computer and write
them to the partition. MicroPython reads bytecode directly from flash. Native
and Viper functions in a ROMFS module load their machine code into RAM.

The ESP32 Audio Kit (`ESP32_GENERIC` `AUDIO_KIT`) ships its Python libraries
in ROMFS. Flash the merged `firmware.bin` at `0x1000` to update the app,
partition table and matching ROMFS together. An app-only update or an ESP-IDF
`idf.py flash` from the build directory can leave the board with no ROMFS
or an older set of libraries.

The kit's writable filesystem is 152 KB at `0x3DA000`, and a board that
already has it there keeps its files. The images in `staged-0.8.3.dev5-20261203`
and `staged-final-20261204` put it at `0x3E0000` instead, and so can an image
you built yourself. Coming from one of those, the filesystem starts empty, so
copy your files off the board first.

The Arduino GIGA R1 also ships its Python libraries in ROMFS. It writes the
ROMFS separately when you [flash the board](flash-a-board.md#stm32-arduino-giga-r1-wifi).

## Check the board has one

```python
import vfs
print(vfs.rom_ioctl(1))   # how many ROMFS partitions: 1
```

An `AttributeError` means the firmware was built without ROMFS, and 0 means it
has no partition for one. For a board of your own, see
[add a ROMFS partition](#add-a-romfs-partition-to-a-board) below.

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

Deploying replaces the whole partition. On an Audio Kit or GIGA, start with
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

## Add a ROMFS partition to a board

This needs one firmware build. On esp32, turn ROMFS on in the variant's
`mpconfigvariant.cmake`:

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
manifest by including `modules/romfs_manifest.py`. Pass the boot and recovery
files in `keep`. The ESP32 build sizes the app and ROMFS within the range
those two partitions occupy in the variant's table, then includes the ROMFS
in `firmware.bin`. [Add a board variant](add-a-board-variant.md) covers the
variant files.
