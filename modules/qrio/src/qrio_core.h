// qrio's engine: a picture in, QR codes out. Platform-neutral C over quirc,
// with no interpreter in it. Each host (MicroPython's mod_qrio.c, the CPython
// extension, the tests) wraps these calls and defines qrio_alloc() and
// qrio_free() (qrio_alloc.h).
//
// The picture. A decoder is made for one size. qrio_scan() reads a buffer of
// that size in one of the pixel formats below, turns it into the greyscale
// quirc wants in memory the decoder owns, and finds the codes in it. It never
// writes to the buffer, never keeps a pointer to it, and has finished with it
// when it returns, so a camera's frame can be given back or overwritten at
// once.
//
// The shape follows CircuitPython's qrio. The differences, each on purpose:
// every allocation is checked, the buffer is checked in 64-bit arithmetic,
// ODD_BYTES reads the odd bytes (CircuitPython's reads the even ones), 16-bit
// pixels are read a byte at a time so a buffer need not be aligned, and a
// decoder's size is bounded.
//
// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#ifndef QRIO_CORE_H
#define QRIO_CORE_H

#include <stddef.h>
#include <stdint.h>

// Pixel formats. The numbers are the ones docs/reference/pixel-formats.md
// gives: RGB565 and GS8 are framebuf's, and EVEN_BYTES and ODD_BYTES are the
// two packed 4:2:2 layouts, YUY2 (Y first) and UYVY (Y second).
#define QRIO_RGB565 1            // 16 bits, native byte order; the green is read
#define QRIO_EVERY_BYTE 6        // one byte of grey a pixel (GS8)
#define QRIO_EVEN_BYTES 19       // two bytes a pixel, grey in the first (YUY2)
#define QRIO_ODD_BYTES 20        // two bytes a pixel, grey in the second (UYVY)
#define QRIO_RGB565_SWAPPED 23   // RGB565 with its two bytes the other way round

// The largest picture a decoder takes: each side, and the pixels in all. It
// keeps every product the engine computes inside 32 bits. A picture that
// fits and still wants more memory than there is fails as QRIO_E_MEMORY.
#define QRIO_MAX_SIDE 16383
#define QRIO_MAX_PIXELS (1 << 26)

// Errors, all negative. qrio_decode() also returns quirc's own errors, which
// are positive: qrio_strerror() names both.
#define QRIO_E_MEMORY (-1)       // an allocation failed; nothing changed
#define QRIO_E_SIZE (-2)         // the width or height is out of range
#define QRIO_E_POLICY (-3)       // not one of the pixel formats above
#define QRIO_E_SHORT (-4)        // the buffer is smaller than the picture
#define QRIO_E_INDEX (-5)        // no such code

typedef struct qrio qrio_t;

// A code's place in the picture: its corners from the top left, clockwise,
// and its size in modules.
typedef struct {
    int x[4];
    int y[4];
    int size;
} qrio_position_t;

// A decoded code. payload points into the decoder and stays until its next
// qrio_scan(), qrio_decode() or qrio_destroy(): copy it first. Where the code
// names an encoding (an ECI), eci is its number; 0 means it names none.
typedef struct {
    const uint8_t *payload;
    size_t length;
    uint32_t eci;
    int mode;                    // the highest mode used: 1 numeric, 2 alphanumeric, 4 byte, 8 kanji
    int version;                 // 1 to 40
    int ecc_level;               // 0 M, 1 L, 2 H, 3 Q (quirc's order)
} qrio_result_t;

// 0 when width by height is a size a decoder takes, else QRIO_E_SIZE.
int qrio_check_size(long width, long height);

// Bytes a picture of that size occupies in `policy`, or 0 if either is bad.
size_t qrio_picture_bytes(long width, long height, int policy);

// A decoder for width by height pictures, or NULL when it has no memory. The
// size must pass qrio_check_size().
qrio_t *qrio_create(int width, int height);
void qrio_destroy(qrio_t *q);
int qrio_width(const qrio_t *q);
int qrio_height(const qrio_t *q);

// Resize: 0, or QRIO_E_SIZE or QRIO_E_MEMORY with the decoder as it was.
int qrio_resize(qrio_t *q, int width, int height);

// Look for codes in the picture at buf, len bytes of it. Returns how many
// there are (0 to 64), or QRIO_E_POLICY, QRIO_E_SHORT or QRIO_E_MEMORY. A
// successful scan replaces the last one's results; a resize clears them.
int qrio_scan(qrio_t *q, const void *buf, size_t len, int policy);

// Where code `index` of the last scan is: 0, or QRIO_E_INDEX.
int qrio_position(qrio_t *q, int index, qrio_position_t *out);

// Decode code `index` of the last scan: 0 on success, QRIO_E_INDEX,
// QRIO_E_MEMORY, or a positive quirc error (the code is there but unreadable:
// qrio_strerror() says why).
int qrio_decode(qrio_t *q, int index, qrio_result_t *out);

const char *qrio_strerror(int err);

// The name CircuitPython gives an ECI ("utf-8", "iso-8859-2", ...), or NULL
// for one it has no name for.
const char *qrio_eci_name(uint32_t eci);

#endif
