// gifio's decoder under the compiler's sanitizers, with no MicroPython.
//
//   gcc -g -O1 -fsanitize=address,undefined -fno-sanitize=shift
//       -fno-sanitize-recover=all -I../src -I../third_party/animatedgif
//       fuzz_decoder.c ../src/gifio_core.c ../third_party/animatedgif/gif.c -o fuzz_decoder
//   ./fuzz_decoder corpus/*.gif
//
// Each file is played whole, then cut short at up to 1000 lengths, then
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

static void play(const uint8_t *data, int32_t size) {
    uint8_t *file = malloc(size ? size : 1);
    memcpy(file, data, size);
    memory_file_t m = { file, size, 0 };
    gifio_reader_t *r = malloc(sizeof(*r));
    gifio_reader_init(r, file_read, file_seek, &m, size);
    const char *why = gifio_reader_scan(r);
    // A changed byte can ask for a canvas of gigabytes, which MicroPython
    // answers with MemoryError; here it is skipped.
    if (why == NULL && (long)r->info.width * r->info.height <= 4000000) {
        size_t pixels = (size_t)r->info.width * r->info.height;
        uint16_t *canvas = calloc(pixels, 2);
        uint16_t *saved = r->info.restores_previous ? malloc(pixels * 2) : NULL;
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

int main(int argc, char **argv) {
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
