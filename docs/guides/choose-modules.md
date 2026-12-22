# Choose modules

`--modules` takes a comma-separated list:

```bash
./build.py --port rp2 --board RPI_PICO2 --modules displayif,jpegio,pygraphics,palettes,pdwidgets
```

A name is one of three things:

- **A short name** from [the modules table](../reference/modules.md):
  `displayif`, `pygraphics`, `omnipython`.
- **A path**, to a module of your own: a directory with a `manifest.py`, or a
  C module with its `micropython.mk` or `micropython.cmake`.
- **`all`**: every module except the opt-in ones. `picotts`, `tflite`, `vision` and `pdwidgets` are opt-in (each has an `OPT_IN` file saying why), so name them to get them:
  `--modules all,pdwidgets`, `--modules all,picotts`, and for tflite and vision
  [Use esp-vision's modules](use-esp-vision-modules.md). On the unix and windows
  ports `all` takes `tflite` too, since flash is no concern on a computer.
  On ESP32 boards `all` leaves out `audiovorbis`, the Ogg Vorbis decoder: add it
  with `--modules all,audiovorbis`, or add it to a running board with
  `import omip as mip` and `mip.install("audiovorbis")`.
  On CircuitPython, `all` also leaves out each module that doesn't build there
  yet, and the build says which and why
  ([the table](../reference/modules.md#which-modules-build-on-circuitpython)).

A module never brings another, and nothing checks dependencies. If you name
`audioinstruments`, `audioeffects`, `tflite` or `vision`, name `ulab` too, or use `all`.
For castio, include `tsmux` in the firmware: its standalone native package
does not provide the C interface castio uses. Once published, stock MicroPython
with `omip` installed can install tsmux for Python programs with
`omip.install("tsmux")`.

## Python packages from omnipython-lib

Our Python-only packages come from omnipython-lib: `omnipython`, `palettes`,
`pdwidgets`, `audioinstruments` and `audioeffects` are modules whose manifest
requires them from it. Any other package of it, such as a board config, can be named too.

## The desktop board config

The desktop `omnipython` variants freeze a board config that imports
`displaydev`. `displaydev` is frozen only when `--modules` names `omnipython` or
`all`, so without one of them `import board_config` fails:

```bash
./build.py --port unix --variant omnipython --modules omnipython,displayif,pygraphics
```

## A smaller image

`all` is large. On a small flash, name only what your project uses:
[Fit firmware on a small flash](fit-firmware-on-a-small-flash.md).
`audioinstruments` and `audioeffects` can be cut down to the instruments and
effects you use:
[Build with a few instruments and effects](build-with-a-few-instruments.md).
