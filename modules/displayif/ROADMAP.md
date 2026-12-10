# Roadmap

displayif is heading toward faster, tear-free refreshes on big panels, by
letting a drawing layer work with the panel's own memory rather than around it.

## Refresh

- A documented way to draw straight into a panel's own framebuffer: ask the
  display for a writable surface, its stride and pixel order, and learn when
  it stops being valid. That saves a full-frame copy on every present.
- A shared dirty-region contract, so a drawing layer that knows which rows
  changed can tell the display, instead of each blit working it out again.

## Ports

- Hardware runs still to do: RK043 (mimxrt eLCDIF), RT1170 DSI.
- mimxrt `i80bus`: a board config in omnipython, and an optional DMA path for
  bulk transfers.

## Stock MicroPython

- Cleanup at soft reset through finalisers and root pointers, the way
  MicroPython's own modules do it, instead of wrapping `gc_sweep_all` and
  `mp_deinit` at link time, so displayif builds into an unpatched MicroPython.
- A bus a port can't drive is simply absent: `import qspibus` fails there, as
  MicroPython's own modules do, instead of giving a class that raises when you
  build it. Code that caught the constructor's error checks the import instead.
- `qspibus` proven with a panel on a board, or retired.

Bugs, and things you need that don't work yet, go to
[issues](https://github.com/PyDevices/omnipython-builds/issues).
