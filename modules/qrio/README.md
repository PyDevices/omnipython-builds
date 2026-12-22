# qrio — read QR codes from camera pictures

`import qrio` finds QR codes in a picture and gives you the bytes inside.
It has CircuitPython's `qrio` API, so code written for a CircuitPython
camera runs here, on MicroPython boards and on a desktop.

```python
import qrio

decoder = qrio.QRDecoder(320, 240)
for code in decoder.decode(frame, qrio.PixelPolicy.RGB565):
    print(code.payload)         # the bytes in the code
```

`frame` is any buffer: a `bytes`, a `bytearray`, a `memoryview`, or the frame
`cameraio` hands you. The decoder reads it and leaves it alone, so a camera
can reuse the frame as soon as the call returns, and `payload` is a copy that
stays good after it does.

[`examples/qrio_simpletest.py`](examples/qrio_simpletest.py) draws a code and
reads it back, with nothing but the module.

## Where it runs

| Where | How |
|---|---|
| MicroPython | A C module on every port. `--modules all` has it, or `--modules qrio` for just this. Stock MicroPython can load it as a [native `.mpy`](#native-mpy). |
| CircuitPython | CircuitPython has its own `qrio`. Boards turn it on with `CIRCUITPY_QRIO = 1`, which the ESP32-P4 boards here set. |
| CPython | Run `python3 -m pip install ./modules/qrio` from a checkout of this repository. The extension builds from the bundled C source and needs a C compiler and Python headers. The distribution is named `omnipython-qrio`, and you use `import qrio`. |

All three run the same engine, [quirc](third_party/quirc/ORIGIN.txt).

## API

### `qrio.QRDecoder(width, height)`

A decoder for pictures `width` by `height` pixels. Each side is 1 to 16383
and the two multiply to at most 67,108,864, checked before any memory is
taken: a size outside that raises `ValueError`. `width` and `height` are
properties you can set to change what size of picture it expects; a size it
can't take raises `ValueError` and leaves the old one. On MicroPython and
CPython, use a `with` block or call `deinit()` to free the decoder's memory.
Later use raises `ValueError`. On CircuitPython, the garbage collector
reclaims the decoder when you drop it.

A decoder is not safe to share between threads or interrupts.

### `decode(buffer, pixel_policy=PixelPolicy.EVERY_BYTE)`

Returns a list with one `QRInfo` for each code it could read, possibly
empty. A code it found but couldn't read (damage beyond what the error
correction repairs) is left out.

| Field | |
|---|---|
| `payload` | `bytes`: what the code holds, exactly. A code of text holds the text's bytes in the code's own encoding. |
| `data_type` | The encoding the code says its text is in, such as `"utf-8"` or `"shift_jis"`, taken from the code's ECI. `None` when the code says nothing, which most do: then the bytes are whatever the code's maker used, and URLs and ASCII text are fine as they are. A number for an ECI that has no name here. |

A `QRInfo` is a named tuple: `payload, data_type = code` works too.

### `find(buffer, pixel_policy=PixelPolicy.EVERY_BYTE)`

Returns a list with one `QRPosition` for each code it found, without reading
them: nine numbers, `top_left_x`, `top_left_y`, then the same for
`top_right`, `bottom_right` and `bottom_left`, and `size` in modules. The
corners go clockwise from the one at the code's own top left, so they tell
you how the code is turned. It is faster than `decode()`, and it lists codes
`decode()` couldn't read.

### `PixelPolicy`

Use the named policies across interpreters. On MicroPython and CPython,
the numbers follow the [pixel format table](../../docs/reference/pixel-formats.md).
CircuitPython uses enum values.

| Name | Number | A pixel is |
|---|---|---|
| `EVERY_BYTE` | 6 | one byte of grey: `cameraio`'s `GRAYSCALE`, `framebuf.GS8` |
| `RGB565` | 1 | two bytes, the chip's own byte order: `framebuf.RGB565`. The green bits are read |
| `RGB565_SWAPPED` | 23 | RGB565 with its two bytes the other way round |
| `EVEN_BYTES` | 19 | two bytes, grey in the first: the Y of YUY2 (Y0 U Y1 V) |
| `ODD_BYTES` | 20 | two bytes, grey in the second: the Y of UYVY (U Y0 V Y1) |

### Errors

| Raised | When |
|---|---|
| `ValueError` | a size or `pixel_policy` that isn't one of the above, or a decoder used after `deinit()` |
| `IndexError` | `buffer` holds fewer bytes than the picture does in that format. A longer buffer is fine: the rest is not read |
| `TypeError` | a wrong type: a `pixel_policy` that isn't an integer, or a `buffer` that isn't one |
| `MemoryError` | an allocation failed. The decoder is as it was |

## From a camera

```python
decoder = qrio.QRDecoder(camera.width, camera.height)
frame = camera.frame()
if frame is not None:
    for code in decoder.decode(frame, qrio.PixelPolicy.RGB565):
        print(code.payload)
```

Use the policy that matches the camera's frame format. `cameraio` frames
are borrowed until the next `take()` or `frame()` call. `decode()` finishes
reading before it returns. The payload stays valid after you take another frame.

An uncompressed grey frame (`GRAYSCALE`) is the cheapest to read, and the
quickest to decode. Make the camera's picture large enough that a module of
the code is about 3 pixels across or more: a code that fills a 320x240 frame
reads, and a small one in the corner may need more.

## Limits

- Memory is held as soon as you make the decoder, whatever you decode: about
  one byte a pixel and 27 KB: 45,560 bytes for 160x120, 104,440 for 320x240
  and 337,400 for 640x480, from a counting allocator on a 64-bit host. Reading
  a code takes about 9 KB more while it runs (8,912 bytes for a version 1 code). On MicroPython all of it comes
  from the heap in blocks the garbage collector scans, so it is worth making
  the decoder once and keeping it, and calling `deinit()` on one you drop.
- The clean-frame tests at error correction level L read a version 24 code
  with 100 bytes at 8 pixels per module and a version 17 code with 600 bytes
  at 6 pixels per module. It follows up to 32 finder corners in a picture,
  so about ten codes at most. A code seen in a mirror isn't read.
- At version 40 and error correction level L, the QR specification allows
  up to 2,953 bytes in byte mode. quirc uses an 8,896-byte payload buffer.

## Native `.mpy`

Build qrio for stock MicroPython v1.29.0 without rebuilding firmware:

```bash
make -C modules/qrio/natmod MPY_DIR=/path/to/micropython ARCH=x64
```

The file needs firmware with object representation A, and importing it
raises `ImportError` on any other. Some stock boards, such as the Arduino
Giga, use representation C.

Install pyelftools and `ar` for Python and the compiler for your `ARCH`, then
copy `qrio.mpy` to a folder on `sys.path`. A `qrio` package folder or
`qrio.py` in the same folder takes precedence.

| `ARCH` | Chips | Size (bytes) | Toolchain |
|---|---|---|---|
| `x64` | unix port on x86-64 | 22,162 | `gcc` |
| `xtensawin` | ESP32, ESP32-S3 | 18,880 | `xtensa-esp-elf-gcc` |
| `rv32imc` | ESP32-C3, ESP32-C6, ESP32-P4 | 25,749 | `riscv64-unknown-elf-gcc` with picolibc |
| `armv6m` | RP2040 | 22,908 | `arm-none-eabi-gcc` |
| `armv7emsp` | RP2350 in Arm mode, STM32 with a single-precision FPU | 17,304 | `arm-none-eabi-gcc` |

When you publish a `qrio-vX.Y.Z` release, untick **Set as latest**.

## Compatibility with stock CircuitPython

The OmniPython CircuitPython firmware includes the pixel-policy, encoding,
size and alignment fixes below. Stock CircuitPython behavior depends on its
version.

- **`ODD_BYTES` reads the odd bytes.** CircuitPython's reads the even ones,
  the same as `EVEN_BYTES`, so a UYVY picture decodes as noise there.
- **`data_type` is the code's encoding, or `None`.** Known encodings use
  CircuitPython's spelling, such as `"iso_8859-2"`. Stock CircuitPython
  looks up the name using the QR data mode, so it returns `"iso_8859-2"`
  even for a plain URL with no encoding declared.
- **Bad sizes and short buffers raise, and don't read past the end.**
  CircuitPython doesn't check that the decoder was made, that its size is
  sane, or that the width and height multiplied by two fit an `int`.
- **`QRInfo` and `QRPosition` are named tuples**, not classes you can test
  with `isinstance` on MicroPython.
- **`deinit()` and the `with` block** are here. CircuitPython frees on garbage
  collection only.
- **An RGB565 buffer needn't be 2-byte aligned**, so a `memoryview` slice of
  a frame is fine.
- **quirc is fixed in four places** (an allocation that isn't checked, one
  that leaks, a pointer left dangling, and a copy from nothing): the changes are listed in
  [ORIGIN.txt](third_party/quirc/ORIGIN.txt).

## Tests

```
python3 tests/test_qrio.py            # with qrio installed
micropython tests/test_qrio.py        # on MicroPython built with qrio
cc -g -O1 -fsanitize=address,undefined -fno-sanitize-recover=all \
   -Isrc -Ithird_party/quirc tests/fuzz_core.c src/qrio_core.c src/qrio_quirc.c -lm \
   -o fuzz_core && ./fuzz_core        # the engine, with each allocation failing in turn
```

`test_qrio.py` draws the codes in it, so it needs no camera and no files. A
code in it is made by `tests/make_fixtures.py`, which needs `segno`.
