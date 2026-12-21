# Pixel formats

Every module here that takes or returns pixels numbers its formats the way
MicroPython's `framebuf` does, so `framebuf.RGB565`, `pngio.RGB565`,
`jpegio.RGB565`, `gifio.RGB565`, `pixelops.RGB565` and `cameraio.PixelFormat.RGB565` are the
same number and you can pass one module's constant to another. A name means
the same bytes in every module that has it.

Formats `framebuf` doesn't have start at 16, which leaves room for any that
MicroPython adds.

| Number | Name | Bytes | Modules |
|---|---|---|---|
| 0 | `MONO_VLSB` | one bit a pixel, columns of eight down a byte | framebuf |
| 1 | `RGB565` | 16 bits, the chip's native byte order | framebuf, pngio, jpegio, gifio, pixelops, cameraio, qrio |
| 2 | `GS4_HMSB` | four bits of grey, leftmost in the high half | framebuf |
| 3 | `MONO_HLSB` | one bit a pixel, leftmost in the top bit | framebuf, pngio |
| 4 | `MONO_HMSB` | one bit a pixel, leftmost in the low bit | framebuf |
| 5 | `GS2_HMSB` | two bits of grey, leftmost in the low bits | framebuf |
| 6 | `GS8` | one byte of grey (cameraio calls it `GRAYSCALE`) | framebuf, pngio, jpegio, gifio, pixelops, cameraio, qrio (as `EVERY_BYTE`) |
| 16 | `RGB888` | R, G, B | pngio, pygraphics |
| 17 | `BGR888` | B, G, R (what ESP-IDF and LVGL call RGB888) | pixelops |
| 18 | `BGRA8888` | B, G, R, A (what ESP-IDF and LVGL call ARGB8888) | pixelops |
| 19 | `YUY2` | 4:2:2, Y0 U Y1 V for each pair of pixels | pixelops, qrio (as `EVEN_BYTES`, reads the Y bytes) |
| 20 | `UYVY` | 4:2:2, U Y0 V Y1 for each pair of pixels | pixelops, qrio (as `ODD_BYTES`, reads the Y bytes) |
| 21 | `YUV420` | the ESP32-P4's packed 4:2:0: U Y Y on the first line of each pair, V Y Y on the second | pixelops |
| 22 | `JPEG` | a JPEG file | cameraio |
| 23 | `RGB565_SWAPPED` | RGB565 with its two bytes the other way round | gifio, qrio |
| 24 | `BGR565` | 16 bits, native byte order, blue in the top five | gifio |
| 25 | `BGR565_SWAPPED` | BGR565 with its two bytes the other way round | gifio |

`tests/test_pixel_formats.py` reads this table and fails when a module's
source gives one of these names another number.
