# Build for CircuitPython

The same command builds OmniPython CP (CircuitPython-compatible) firmware:
CircuitPython with our C modules compiled in, for CircuitPython's own ports and
boards. Add `--interpreter circuitpython`:

```bash
./build.py --interpreter circuitpython --port raspberrypi \
    --board adafruit_feather_rp2040 --modules pygraphics
./build.py --interpreter circuitpython --port unix --modules pygraphics
```

Ports and boards are CircuitPython's own (`raspberrypi`, `atmel-samd`,
`espressif`, `unix` and the rest), with boards named by their directories
under `ports/<port>/boards/`. Boards CircuitPython has no definition for are
ours: [the boards table](../reference/boards.md#circuitpython-boards).

Output lands in `builds/circuitpython/<port>/<board or variant>/`, with the
same build record. The unix port builds CircuitPython's default variant,
`coverage`, unless you name another.

## circuitpython.exe for Windows

CircuitPython has no Windows interpreter of its own, so the build adds a
`windows` port: the unix port's interpreter and its `coverage` variant's
modules, cross-built with MinGW from Linux or WSL:

```bash
sudo apt-get install gcc-mingw-w64-x86-64 autoconf automake libtool libltdl-dev
./build.py --interpreter circuitpython --port windows --modules all
```

It writes `builds/circuitpython/windows/coverage/circuitpython.exe`. It has
`ffi` and `uctypes` for calling Windows DLLs, and no threads, `termios` or
`select.poll` on files.

[The modules table](../reference/modules.md#which-modules-build-on-circuitpython)
says which modules build on CircuitPython and why a module is left out.

## Make arguments

Arguments the script doesn't recognise go to make. `CIRCUITPY_ULAB=0`, for
example, frees flash on a small board:

```bash
./build.py --interpreter circuitpython --port espressif \
    --board adafruit_qtpy_esp32_pico --modules audiodsp CIRCUITPY_ULAB=0
```

They are part of the build record: a build with different ones starts from an
empty build directory, because CircuitPython's generated module table would
otherwise keep the old set.

## Builds from Linux or WSL only

A CircuitPython build runs on Linux or WSL. How it differs from a MicroPython
build is in [How a CircuitPython build differs](../how-it-works/circuitpython.md).
