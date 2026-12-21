// gifio's decoder under the compiler's sanitizers, with no MicroPython.
//
//   gcc -g -O1 -fsanitize=address,undefined -fno-sanitize=shift
//       -fno-sanitize-recover=all -I../src -I../third_party/animatedgif
//       fuzz_decoder.c ../src/gifio_core.c ../third_party/animatedgif/gif.c -o fuzz_decoder
//   ./fuzz_decoder corpus/*.gif
//
// First come 57,585 canvases too large for a 32-bit count of bytes. Then
// each file is played whole, then cut short at up to 1000 lengths, then
// 2000 times with one to three bytes changed. A damaged file may play or be
// refused; what it may not do is read or write outside the file, the canvas
// or the line buffer, each of which is allocated at its exact size so the
// address sanitizer sees the first byte past it. The run prints how many
// played and how many were refused, and exits 0 unless a sanitizer stopped it.
//
// The shift check is off for AnimatedGIF's own `c << 24` on an int, which
// every compiler this builds with turns into the intended 32-bit load.
//
// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "gifio_core.h"

typedef struct {
    const uint8_t *data;
    int32_t size;
    int32_t pos;
} memory_file_t;

static int32_t file_read(GIFFILE *f, uint8_t *buf, int32_t len) {
    memory_file_t *m = f->fHandle;
    if (len <= 0) {
        return 0;
    }
    if (len > m->size - m->pos) {
        len = m->size - m->pos;
    }
    memcpy(buf, m->data + m->pos, len);
    m->pos += len;
    f->iPos += len;
    return len;
}

static int32_t file_seek(GIFFILE *f, int32_t position) {
    memory_file_t *m = f->fHandle;
    if (position < 0) {
        position = 0;
    } else if (position > f->iSize) {
        position = f->iSize;
    }
    m->pos = position;
    f->iPos = position;
    return position;
}

static long played, refused;

// What the board is taken to have free for one bitmap.
#define HEAP_BYTES 8000000u

static void play(const uint8_t *data, int32_t size) {
    uint8_t *file = malloc(size ? size : 1);
    memcpy(file, data, size);
    memory_file_t m = { file, size, 0 };
    gifio_reader_t *r = malloc(sizeof(*r));
    gifio_reader_init(r, file_read, file_seek, &m, size);
    const char *why = gifio_reader_scan(r);
    // The canvas is sized the way a 32-bit MicroPython sizes it: its bytes
    // counted in 32 bits, which wrap for a canvas the scan should have
    // refused, so a canvas let through too large is allocated too small here
    // and the sanitizer sees the first write past it. One of more than
    // HEAP_BYTES is MemoryError there and is skipped here.
    uint32_t bytes = why == NULL ? (uint32_t)r->info.width * (uint32_t)r->info.height * 2u : 0;
    if (why == NULL && bytes <= HEAP_BYTES) {
        uint16_t *canvas = calloc(bytes ? bytes : 1, 1);
        uint16_t *saved = r->info.restores_previous ? malloc(bytes ? bytes : 1) : NULL;
        uint8_t *line = malloc(r->info.width);
        gifio_reader_attach(r, canvas, saved, line);
        int frames = r->info.frame_count > 40 ? 40 : r->info.frame_count;
        int32_t delay;
        for (int i = 0; i < frames + 2 && why == NULL; i++) {
            why = gifio_reader_next(r, &delay);
        }
        free(canvas);
        free(saved);
        free(line);
    }
    if (why == NULL) {
        played++;
    } else {
        refused++;
    }
    free(r);
    free(file);
}

static unsigned seed = 12345;

static unsigned next_random(void) {
    seed = seed * 1103515245u + 12345u;
    return seed >> 8;
}

// One 1x1 frame at (0, 1) on a canvas of the size given.
static void play_canvas(unsigned width, unsigned height) {
    uint8_t file[] = {
        'G', 'I', 'F', '8', '9', 'a', width & 255, width >> 8, height & 255, height >> 8, 0x80, 0, 0,
        0, 0, 0, 255, 255, 255,
        ',', 0, 0, 1, 0, 1, 0, 1, 0, 0,
        2, 2, 0x4c, 0x01, 0, ';',
    };
    play(file, sizeof(file));
}

int main(int argc, char **argv) {
    // Canvases whose bitmap's size wraps in 32 bits, each to a small number:
    // every width whose square does, and the largest canvas there is.
    play_canvas(2, 2);
    if (played != 1) {
        fprintf(stderr, "the canvas file does not play at 2x2\n");
        return 2;
    }
    for (unsigned side = 46341; side <= 65535; side++) {
        play_canvas(side, side);
        play_canvas(side, 65535);
        play_canvas(32768, side);
    }
    for (int a = 1; a < argc; a++) {
        FILE *f = fopen(argv[a], "rb");
        if (f == NULL) {
            perror(argv[a]);
            return 2;
        }
        fseek(f, 0, SEEK_END);
        long size = ftell(f);
        rewind(f);
        uint8_t *good = malloc(size), *damaged = malloc(size);
        if (fread(good, 1, size, f) != (size_t)size) {
            perror(argv[a]);
            return 2;
        }
        fclose(f);

        play(good, size);
        long step = size > 2000 ? size / 1000 : 1;
        for (long cut = 0; cut < size; cut += step) {
            play(good, cut);
        }
        for (int trial = 0; trial < 2000; trial++) {
            memcpy(damaged, good, size);
            for (int flips = 1 + trial % 3; flips > 0; flips--) {
                long at = next_random() % size;
                // Three in four land past a 256-colour palette, where the blocks are.
                if (trial % 4 && size > 800 && at < 781) {
                    at = 781 + at % (size - 781);
                }
                damaged[at] ^= 1 + next_random() % 255;
            }
            play(damaged, size);
        }
        free(good);
        free(damaged);
    }
    printf("%ld played, %ld refused, none read or wrote out of bounds\n", played, refused);
    return played > 0 && refused > 0 ? 0 : 1;
}
