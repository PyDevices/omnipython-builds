# Reference

This repository has no Python package to document, so these pages are tables:
what [`build.py`](https://github.com/PyDevices/omnipython-builds/blob/main/build.py) takes, the modules you can name, the boards and variants
built, and the files that pin what a build uses.

- [The build command](build-command.md): every option, environment variable and
  where output goes.
- [Modules](modules.md): the short names `--modules` takes, and which build on
  CircuitPython.
- [Boards and variants](boards.md): the command for each board, and every variant
  in [`variants/`](https://github.com/PyDevices/omnipython-builds/tree/main/variants) and [`boards/`](https://github.com/PyDevices/omnipython-builds/tree/main/boards).
- [Names stock MicroPython doesn't have](micropython-additions.md): what
  our patches add to MicroPython's own modules.
- [Pixel formats](pixel-formats.md): the one numbering every module that
  takes pixels shares, framebuf's.
- [Files and pins](files.md): `DEPENDENCIES.lock`, the patch series and
  the scripts.

```{toctree}
:hidden:

build-command
modules
boards
micropython-additions
pixel-formats
files
```
