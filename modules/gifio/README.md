# gifio — play and write animated GIFs

`import gifio` plays an animated GIF from a file into an RGB565 buffer, a
frame at a time, and writes RGB565 frames out as a GIF. It has CircuitPython's
`gifio` classes, `OnDiskGif` and `GifWriter`, without needing displayio.

```python
import gifio, time

with gifio.OnDiskGif("clip.gif") as gif:
    for _ in range(gif.frame_count):
        delay = gif.next_frame()            # draws into gif.bitmap, RGB565
        show(gif.bitmap, gif.width, gif.height)
        time.sleep(delay)

with gifio.GifWriter("out.gif", 120, 80, gifio.RGB565) as writer:
    writer.add_frame(fb, 0.1)               # fb: 120 * 80 RGB565 pixels
```

A player reads the file as it plays, so it holds about 24 KB and its bitmap
however long the GIF is. It is a MicroPython C module, on every port
(`--modules all` has it). CircuitPython has its own `gifio`.

[`examples/gifio_simpletest.py`](examples/gifio_simpletest.py) writes a short
animation, plays it back, and checks every pixel.

## API

### `gifio.OnDiskGif(file)`

`file` is a path, or a file you opened in binary mode that can seek. Opening
reads through the file once to count its frames and check its structure. Use
it in a `with` block or call `deinit()` when done: that gives back the
decoder's memory, and closes the file if you gave a path. A file you opened
stays open.

| Property | |
|---|---|
| `width`, `height` | The GIF's canvas, in pixels. |
| `bitmap` | A `bytearray` of `width * height` RGB565 pixels in native byte order, what displaydev framebuffers hold, row after row with nothing between. The same object for the life of the `OnDiskGif`. |
| `palette` | Always `None`. |
| `frame_count` | How many frames the file has. |
| `duration` | Seconds for one pass: the sum of the delays `next_frame()` returns. |
| `min_delay`, `max_delay` | The shortest and longest of those delays. |

### `next_frame() -> float`

Draws the next frame into `bitmap` and returns how many seconds to show it.
Frames are drawn over one another the way the file asks: transparent pixels
keep what is underneath, and a frame that asks to be removed (to the
background, or to what was there before it) is removed before the next is
drawn. After the last frame it starts again from the first, on an empty
canvas.

Don't resize `bitmap`: `next_frame()` raises `ValueError` if you have.

### What `bitmap` holds and what `next_frame()` returns

Exactly, for comparing against another decoder or writing a stand-in:

- **Before the first `next_frame()`**, `bitmap` is all zeros.
- **A pixel no frame has drawn is 0**, which is black. A GIF's transparent
  pixels have no colour to give, and its background colour is not painted
  first.
- **A transparent pixel in a frame** leaves `bitmap` as it was there.
- **The delay** is the frame's, in seconds: hundredths in the file, so 0.07
  for 7. A frame whose delay is 0 returns 0.1. A frame with no graphic
  control extension, the block that carries the delay, returns 0.0. A delay of
  0.01 is returned as 0.01.
- **`duration`, `min_delay` and `max_delay`** count those same numbers: a
  delay of 0 counts as 0.1, and a frame with no extension as 0.0, so
  `min_delay` is 0.0 for a file that has one. `duration` stops at
  2,147,483.647 seconds, which takes more than 3,276 frames of the longest
  delay to reach.
- **A frame that asks to be left in place**, or asks for nothing, stays, and
  the next frame is drawn over it.
- **A frame that asks to be removed to the background** has its rectangle
  filled before the next frame is drawn. If the frame named a transparent
  colour the fill is 0. If it named none, the fill is the file's background
  colour, looked up in the palette that frame used (an index past that
  palette is 0).
- **A frame that asks to be removed to what was there before** has its
  rectangle put back to what `bitmap` held just before it was drawn.
- **After the last frame**, the next `next_frame()` zeroes `bitmap` and draws
  frame 0 on it, whatever the last frame asked for. A one-frame GIF does this
  on every call. The first call after a `ValueError` from `next_frame()` does
  the same.
- **After `deinit()`**, every property and `next_frame()` raise `ValueError`,
  "Object has been deinitialized and can no longer be used. Create a new
  object." A second `deinit()` does nothing. A `bitmap` you kept still holds
  the last frame, and nothing writes to it again.

### `gifio.GifWriter(file, width, height, colorspace, loop=True, dither=False)`

`file` is a path to create, or a file you opened for writing in binary mode.
`width` and `height` are 1 to 65535. `loop=False` makes a GIF that plays once.
Use it in a `with` block or call `deinit()`: that is what finishes the file.
It closes the file if you gave a path, and flushes one you opened.

`colorspace` says what `add_frame()` will be given:

| Constant | Number | A pixel is |
|---|---|---|
| `gifio.RGB565` | 1 | 16 bits in native byte order, the same as `framebuf.RGB565` |
| `gifio.RGB565_SWAPPED` | 23 | RGB565 with its two bytes the other way round |
| `gifio.BGR565` | 24 | 16 bits in native byte order, blue in the top five |
| `gifio.BGR565_SWAPPED` | 25 | BGR565 with its two bytes the other way round |
| `gifio.GS8` | 6 | one byte of grey, the same as `framebuf.GS8` |
| `gifio.L8` | 6 | CircuitPython's name for `GS8` |

The numbers are the ones every module here shares
([pixel formats](../../docs/reference/pixel-formats.md)), so `pngio.RGB565`
or `framebuf.GS8` works too.

### `add_frame(bitmap, delay=0.1)`

Writes one frame from a buffer of `width * height` pixels. `delay` is 0 to 655
seconds, kept to the nearest hundredth.

Every file uses the same 128 colours: four levels of red, eight of green and
four of blue, or 128 greys. A colour keeps its top bits, so red and blue come
back within 58 of 255 and green within 29; grey within 1. `dither=True`
patterns colour frames to hide the steps. Frames aren't compressed: a file is
a little over one byte per pixel per frame.

### Errors

A file that can't be opened, read or written raises `OSError`. A file that
isn't a GIF, is cut short or is corrupt raises `ValueError` saying which, from
`OnDiskGif()` when the structure is wrong and from `next_frame()` when a
frame's pixel data is; the next `next_frame()` then starts from the first
frame. A file whose canvas changes while it is open raises `ValueError` from
`next_frame()`: the bitmap keeps the size it was made with. A canvas of more than 1,073,741,823 pixels raises `ValueError` from
`OnDiskGif()` and from `GifWriter()`, before anything is allocated. A
text-mode file or an unknown `colorspace` raises `TypeError`, a
`bitmap` too small for `add_frame()` raises `IndexError`, and anything used
after `deinit()` raises `ValueError`.

## Limits

- An `OnDiskGif` holds 23.9 KB for the decoder on a 64-bit build and 24.9 KB
  on an ESP32-P4, one byte per pixel of width, and the bitmap,
  `width * height * 2` bytes. A GIF with a frame that asks to
  be restored to what was there before holds a second copy of the bitmap.
  A 320x240 GIF is 178 KB, or 331 KB with that kind of frame.
- A `GifWriter` holds 1.2 KB (1.5 KB on an ESP32-P4), whatever the frame
  size.
- Width and height are each 1 to 65535, and width times height is at most
  1,073,741,823 pixels, so that a bitmap's size in bytes fits 32 bits. The
  limit is the same on a 64-bit build.
- Colours are RGB565, made by dropping each channel's low bits. Transparent
  pixels that no frame ever covers are 0, black.
- The loop count in the file is not read: `next_frame()` always wraps.
- On a desktop a 320x240 frame decodes in about 0.7 ms and writes in about
  0.4 ms. An ESP32-P4 decodes a 480x320 frame from a file in flash in 34 ms,
  and plays that file at 18 frames a second with each frame copied to its
  screen. It adds about 14 KB to a firmware.

## Differences from CircuitPython

- `bitmap` is a `bytearray` of native-order RGB565, not a `displayio.Bitmap`.
  CircuitPython's default bitmap holds the same colours byte-swapped.
- `palette` is always `None`, and there is no `use_palette` argument.
- A CircuitPython build keeps CircuitPython's own `gifio`: this module is
  left out of it, and nothing here describes that one.
- `OnDiskGif` takes a path or an open file. Frames that ask to be removed to
  the background or restored are, which CircuitPython leaves in place, and
  each pass starts on an empty canvas.
- `frame_count`, `duration`, `min_delay` and `max_delay` use the delays
  `next_frame()` returns, so they add up.
- A truncated or corrupt file raises `ValueError` where CircuitPython plays
  what it can.
- `colorspace` is one of the constants above, not a `displayio.Colorspace`.
- A `BGR565` frame is written with each colour in its own channel.
- `add_frame()` rounds `delay` to the nearest hundredth, not down, and writes
  straight to the file where CircuitPython buffers a whole frame.
- `GifWriter` takes a path as well as an open file.

## A native .mpy for stock MicroPython

[`natmod/`](natmod) builds `gifio.mpy` from this module's C, with both
classes in it. Build it against the MicroPython release the board runs, since
a native file's format is tied to it:

```bash
make -C modules/gifio/natmod MPY_DIR=/path/to/micropython ARCH=xtensawin
```

| `ARCH` | Chips | Size |
|---|---|---|
| `xtensawin` | ESP32, ESP32-S3 | 10.0 KB |
| `rv32imc` | ESP32-C3, ESP32-C6, ESP32-P4 | 11.6 KB |
| `armv6m` | RP2040 | 10.8 KB |
| `armv7emsp` | RP2350, STM32 | 9.8 KB |
| `x64` | the unix port on a PC | 13.3 KB |

The released `xtensawin` file uses zero-overhead loop instructions that the
ESP32-S2 lacks.

It needs that architecture's GCC on `PATH`, and pyelftools: Espressif's
`xtensa-esp-elf` for `xtensawin`, and `riscv64-unknown-elf-gcc` with picolibc
for `rv32imc`. CI builds all five. The file holds no floating point of its
own, so it runs on a chip with or without an FPU.

A `GifWriter` from the native file is not finished for you when it is
garbage-collected, because a native module can't ask MicroPython for that.
Use `with`, or call `deinit()`, or the file is left without its last byte.
Its `add_frame()` converts `delay` with `float()`, so a string such as
`"0.5"` is accepted where the firmware build raises `TypeError`.

On MicroPython a package folder, or a `.py`, wins over a `.mpy` of the same
name in the same folder, so remove any other `gifio` from that folder.

When you publish a `gifio-vX.Y.Z` release, untick **Set as latest**.

## Tests

[`tests/test_gifio.py`](tests/test_gifio.py) runs on any MicroPython with
gifio: every colorspace written and read back, the delays and the wrap, paths
and streams, `deinit()`, the errors, a file cut at every byte and 3000 damaged
ones, the memory an object holds, and a small file with transparent frames
and each way of removing one, checked against pixels worked out by hand.
[`tests/check_gifio_pillow.py`](tests/check_gifio_pillow.py) checks both ways
on the PC. gifio plays the 51 files [`tests/make_corpus.py`](tests/make_corpus.py)
writes, which cover each disposal method, transparency, local palettes,
interlacing and the edges of the LZW coding, and three from Pillow's encoder:
every frame must equal Pillow's, pixel for pixel. Pillow then reads every file
`GifWriter` wrote. [`tests/fuzz_decoder.c`](tests/fuzz_decoder.c) plays cut
and damaged files, and files that change while they are open, under the
compiler's address sanitizer, with guard bytes around each of the decoder's
own arrays.

```bash
builds/unix/standard/micropython modules/gifio/tests/test_gifio.py --out /tmp/gif
python modules/gifio/tests/check_gifio_pillow.py builds/unix/standard/micropython /tmp/gif
```
