// gifio's decoder under the compiler's sanitizers, with no MicroPython.
//
//   gcc -g -O1 -fsanitize=address,undefined -fno-sanitize=shift
//       -fno-sanitize-recover=all -DGIFIO_RED_ZONES -I../src -I../third_party/animatedgif
//       fuzz_decoder.c ../src/gifio_core.c ../third_party/animatedgif/gif.c -o fuzz_decoder
//   ./fuzz_decoder corpus/*.gif
//
// First come 57,585 canvases too large for a 32-bit count of bytes, and a
// file with more small blocks than the decoder's buffer holds. Then each
// file is played whole, then cut short at up to 1000 lengths, then 2000
// times with one to three bytes changed, then 600 times as a stream that
// changes after it was opened: to a damaged copy, a shorter one, one with a
// larger canvas, or the file before it. A damaged file may play or be
// refused; what it may not do is read or write outside the file, the canvas
// or the line buffer, each of which is allocated at its exact size so the
// address sanitizer sees the first byte past it.
//
// The decoder's own arrays sit side by side in one structure, where the
// sanitizer sees nothing wrong with an index that runs from one into the
// next. -DGIFIO_RED_ZONES puts 64 unused bytes or more before and after each
// of them, and this file poisons those, so a read or a write of any byte
// there stops the run like one outside an allocation does. Before each play
// it asks the sanitizer whether every byte of every zone is poisoned.
//
// The run prints how many played and how many were refused, and exits 0
// unless a sanitizer stopped it.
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

#ifdef GIFIO_RED_ZONES
#include <sanitizer/asan_interface.h>

#define EACH_ZONE(r, DO) \
    DO((r)->gif.ucRedZone0) DO((r)->gif.ucRedZone1) DO((r)->gif.ucRedZone2) DO((r)->gif.ucRedZone3) \
    DO((r)->gif.ucRedZone4) DO((r)->gif.ucRedZone5) DO((r)->gif.ucRedZone6)
#define ZONE_CLOSE(z) \
    ASAN_POISON_MEMORY_REGION(z, sizeof(z)); \
    for (size_t i = 0; i < sizeof(z); i++) { \
        if (!__asan_address_is_poisoned(&(z)[i])) { \
            fprintf(stderr, "the sanitizer does not watch " #z "[%d]\n", (int)i); \
            abort(); \
        } \
    }
#define ZONE_OPEN(z) ASAN_UNPOISON_MEMORY_REGION(z, sizeof(z));

static void zones_close(gifio_reader_t *r) {
    EACH_ZONE(r, ZONE_CLOSE)
}

static void zones_open(gifio_reader_t *r) {
    EACH_ZONE(r, ZONE_OPEN)
}
#else
#define zones_close(r)
#define zones_open(r)
#endif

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
    if (len <= 0) {
        return 0;       // the file has become shorter than where it was read to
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

// Play `data`. When `later` is given, the stream becomes it after `after`
// frames, the way a file does that is written to while it is open: the
// buffers keep the sizes the first file asked for.
static void play_changing(const uint8_t *data, int32_t size, const uint8_t *later, int32_t later_size,
    int after) {
    uint8_t *file = malloc(size ? size : 1);
    memcpy(file, data, size);
    uint8_t *file2 = NULL;
    if (later != NULL) {
        file2 = malloc(later_size ? later_size : 1);
        memcpy(file2, later, later_size);
    }
    memory_file_t m = { file, size, 0 };
    gifio_reader_t *r = malloc(sizeof(*r));
    gifio_reader_init(r, file_read, file_seek, &m, size);
    zones_close(r);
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
            if (file2 != NULL && i == after) {
                m.data = file2;
                m.size = later_size;
                if (m.pos > m.size) {
                    m.pos = m.size;
                }
            }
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
    zones_open(r);
    free(r);
    free(file);
    free(file2);
}

static void play(const uint8_t *data, int32_t size) {
    play_changing(data, size, NULL, 0, 0);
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

static void put16(uint8_t *at, unsigned value) {
    at[0] = value & 255;
    at[1] = value >> 8;
}

// 509 graphic control extensions, then a 1x1 frame with a 256-colour palette
// of its own: 4072 bytes of blocks, 4 short of the decoder's read buffer.
static int play_many_extensions(void) {
    static uint8_t file[13 + 509 * 8 + 10 + 768 + 8];
    uint8_t *p = file;
    memcpy(p, "GIF89a\1\0\1\0\x70\0\0", 13);
    p += 13;
    for (int i = 0; i < 509; i++, p += 8) {
        memcpy(p, "!\xf9\4\0\7\0\0\0", 8);
    }
    memcpy(p, ",\0\0\0\0\1\0\1\0\x87", 10);
    p += 10;
    for (int i = 0; i < 768; i++) {
        *p++ = i * 7;
    }
    memcpy(p, "\x08\x04\x00\x91\x05\x04\x00;", 8);
    long before = played;
    play(file, sizeof(file));
    return played == before + 1;
}

// `file` with a canvas of another size, and that size put wherever a frame
// had the old one.
static void resize(uint8_t *file, long size) {
    static const unsigned sizes[] = { 2000, 65535, 1, 300, 32767 };
    if (size < 13) {
        return;
    }
    for (int axis = 0; axis < 2; axis++) {
        unsigned old = file[6 + axis * 2] | file[7 + axis * 2] << 8;
        unsigned new = next_random() % 4 ? sizes[next_random() % 5] : old + 1 + next_random() % 9;
        if (next_random() % 4 == 0) {
            continue;       // this axis stays
        }
        put16(file + 6 + axis * 2, new);
        for (long at = 13; at + 1 < size; at++) {
            if ((file[at] | file[at + 1] << 8) == old && next_random() % 8) {
                put16(file + at, new);
                at++;
            }
        }
    }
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
    if (!play_many_extensions()) {
        fprintf(stderr, "the file with 509 extensions does not play\n");
        return 2;
    }
    uint8_t *before = NULL;
    long before_size = 0;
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
        for (int trial = 0; trial < 600; trial++) {
            int after = next_random() % 6;
            memcpy(damaged, good, size);
            switch (trial % 4) {
                case 0:
                    damaged[next_random() % size] ^= 1 + next_random() % 255;
                    play_changing(good, size, damaged, size, after);
                    break;
                case 1:
                    play_changing(good, size, good, next_random() % size, after);
                    break;
                case 2:
                    resize(damaged, size);
                    play_changing(good, size, damaged, size, after);
                    break;
                default:
                    if (before != NULL) {
                        play_changing(good, size, before, before_size, after);
                    }
                    break;
            }
        }
        free(before);
        before = good;
        before_size = size;
        free(damaged);
    }
    free(before);
    printf("%ld played, %ld refused, none read or wrote out of bounds\n", played, refused);
    return played > 0 && refused > 0 ? 0 : 1;
}
