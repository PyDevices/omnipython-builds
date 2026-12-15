# How it works

This repository builds MicroPython-compatible and CircuitPython-compatible
firmware with the OmniPython C modules compiled in. It holds our patches to one
pinned MicroPython release, our variants and the build command. It is not a
fork, and it publishes no Python package.

## The model

```text
pinned MicroPython commit (DEPENDENCIES.lock)
   + patches/micropython/ and each module's own patches, one local commit
             |
   upstream board (esp32, rp2)    or    upstream / our variant (unix, windows, webassembly)
   + on esp32: our sdkconfig, appended last (flash size, grown partition table, fragments)
             |
   modules/manifest.py: the port's own content, then the modules you named
             |
   the port's own make  ->  builds/<port>/[<board>/]<variant>/
```

Three choices make a build: the board (or not, on the desktop ports), the
variant (always optional, as with upstream's `make`), and the modules. A module
is a directory with a `manifest.py`, or a C module with its glue, like ulab.
[Choose modules](../guides/choose-modules.md) says how to name them.

## What every image says about itself

Every image carries a `firmware_info` module, written while the build runs, so
a program on the board can say what it is running:

```python
import firmware_info

firmware_info.PACKAGES["omnipython"]  # The version shipped in the image
for title, text in firmware_info.notices():
    print(title)  # this repository's NOTICE, the interpreter's licence, each module's notices
```

`PACKAGES` names each Python package the image carries, with the version its manifest
gives; omip's `versions()` reads it. `notices()` gives the third-party notices
of what this build compiled in: this repository's NOTICE and LICENSE,
MicroPython's or CircuitPython's licence, ESP-IDF's on esp32, micropython-lib's
when the build froze any of it, and the NOTICE and licence files of each C
module and frozen package that carries its own, with the projects each one
vendors. Two builds with different modules carry different notices. They are
deflated into the image, about 16 KB of it on an ESP32-S3 build with every
module (50 KB of text), and inflated only when a program asks.

[`modules/firmware_info.py`](https://github.com/PyDevices/omnipython-builds/blob/main/modules/firmware_info.py)
writes it. It has to see everything the build takes, so the build includes it
after the build's own manifest. On builds that run Python from ROMFS, it
records the packages before the build moves them, then goes into ROMFS with them.

## Why the build tries and then grows

On esp32 and rp2 the build can grow the firmware's share of flash to fit the
image. If the first pass outgrows its slot, the build tries again with a bigger
partition. An ESP32 ROMFS build uses a second pass to fit the app and ROMFS
into the space before the existing filesystem and any coredump partition. On RP2, the linker
reserves ROMFS just before the writable filesystem. The Pico Plus 2 W build
measures the Python image before its final link, then appends the image's pages
to the UF2 at that address.
A saved `sdkconfig` in the build directory
would otherwise pin the wrong partition table for every run after a failed one,
so the build deletes it first and afterwards checks that the configured table is
the one it chose. [Fit firmware on a small flash](../guides/fit-firmware-on-a-small-flash.md)
is the user's side of this.

## Rules

- Upstream is **pinned**. Moving the `micropython` line of `DEPENDENCIES.lock` re-validates every patch.
- Patches are justified in their headers. Never hand-edit a patched tree: change
  the patch and prepare again.
- [`build.py`](https://github.com/PyDevices/omnipython-builds/blob/main/build.py) names no version and no setting. Pins move in the lock files,
  and esp32 settings live in sdkconfig fragments it finds by convention.
- Publishing binaries is a separate decision from this source repository.

## Traps the build already handles

**`BUILD=` and the mpy-cross sub-make.** Passed on its own, `BUILD=` reaches the
mpy-cross sub-make and breaks an esp32 link
([micropython#19667](https://github.com/micropython/micropython/issues/19667)).
Both build systems skip that sub-make when `MICROPY_MPYCROSS` names a built
mpy-cross, so `build.py` builds mpy-cross on its own first and exports its
path.

**Upstream's generic esp32 boards give the app 1.94 MiB**
(`partitions-4MiBplus.csv`), and the kitchen sink is about 4.5 MiB on a P4 and
4.1 MiB on an S3. Autosize handles that, but only if the flash size is right:
gen_esp32part refuses a table larger than the configured flash. Hence `--flash`.

**`make clean` on esp32 is `idf.py fullclean`**, which deletes the whole port's
`managed_components/`. Never run it against a build directory that doesn't exist
yet.

**Two esp32 builds at once in one port race** on `managed_components/`, so
`build.py` builds esp32 one at a time.

## The vst3-engine variants

The `vst3-engine` variants are deliberately narrow. They set `MICROPY_PY_SOCKET`,
`MICROPY_PY_SSL` and `MICROPY_PY_FFI` to 0, so plugin content can't reach the
network or native libraries. A prepared tree carries the Windows networking and
FFI patches regardless; the variant is the guard. Don't swap it for a broader
desktop variant because that one builds.

## More

- [How a CircuitPython build differs](circuitpython.md)
- [How esp-vision's modules are built](esp-vision.md)
- [Where each MicroPython patch belongs](micropython-patches.md)

```{toctree}
:hidden:

circuitpython
esp-vision
micropython-patches
```
