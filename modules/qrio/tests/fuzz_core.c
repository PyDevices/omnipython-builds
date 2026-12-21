// Runs the portable engine under AddressSanitizer and UndefinedBehaviorSanitizer
// with an allocator that fails on demand, so every out-of-memory path runs.
//
//   cc -g -O1 -fsanitize=address,undefined -fno-sanitize-recover=all \
//      -I../src -I../third_party/quirc fuzz_core.c ../src/qrio_core.c \
//      ../src/qrio_quirc.c -lm -o fuzz_core && ./fuzz_core
//
// It reads no files: the pictures are made here from a fixed seed.
//
// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qrio_alloc.h"
#include "qrio_core.h"

static long fail_after = -1;   // allocations left before one fails; -1 never fails
static long live = 0;          // blocks not yet freed

void *qrio_alloc(size_t size) {
    if (fail_after == 0) {
        return NULL;
    }
    if (fail_after > 0) {
        fail_after--;
    }
    void *p = malloc(size);
    if (p != NULL) {
        live++;
    }
    return p;
}

void qrio_free(void *ptr) {
    if (ptr != NULL) {
        live--;
    }
    free(ptr);
}

static uint32_t rng = 2463534242u;
static uint32_t next(void) {
    rng ^= rng << 13;
    rng ^= rng >> 17;
    rng ^= rng << 5;
    return rng;
}

// The numeric code from test_qrio.py, a row of 21 modules to a number, so the
// decode path runs too. Its payload is "0123456789012345".
static const uint32_t CODE[21] = {0x1fd17f, 0x105a41, 0x175f5d, 0x17555d, 0x174f5d, 0x105541, 0x1fd57f, 0x000000, 0x19c12f, 0x1b11cf, 0x135133, 0x03bf10, 0x1b66e3, 0x00131f, 0x1fca6c, 0x1054ec, 0x1755f1, 0x1749cf, 0x17459c, 0x105f16, 0x1fde43};

static const int policies[] = {QRIO_RGB565, QRIO_EVERY_BYTE, QRIO_EVEN_BYTES, QRIO_ODD_BYTES, QRIO_RGB565_SWAPPED, 0, 99, -1};

static void use(qrio_t *q, const uint8_t *buf, size_t len, int policy) {
    int n = qrio_scan(q, buf, len, policy);
    for (int i = 0; i < n; i++) {
        qrio_position_t p;
        qrio_result_t r;
        qrio_position(q, i, &p);
        int err = qrio_decode(q, i, &r);
        if (err == 0 && r.length > 0) {
            volatile uint8_t sink = r.payload[r.length - 1];
            (void)sink;
        }
    }
    qrio_position_t p;
    qrio_result_t r;
    if (qrio_position(q, n, &p) == 0 || qrio_decode(q, n, &r) == 0) {
        fprintf(stderr, "a code past the end was found\n");
        exit(1);
    }
}

// A picture with blocky structure, which makes quirc find capstones.
static void make(uint8_t *g, int w, int h) {
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            int cell = ((x / 4) ^ (y / 4) ^ ((x / 28) * 3) ^ ((y / 28) * 5)) & 1;
            g[y * w + x] = (uint8_t)(cell ? 20 + next() % 20 : 220 + next() % 30);
        }
    }
}

// CODE drawn four pixels a module with a four-module quiet zone.
static int draw_code(uint8_t *g) {
    int side = (21 + 8) * 4;
    memset(g, 230, (size_t)side * side);
    for (int my = 0; my < 21; my++) {
        for (int mx = 0; mx < 21; mx++) {
            if ((CODE[my] >> (20 - mx)) & 1) {
                for (int dy = 0; dy < 4; dy++) {
                    memset(g + ((4 + my) * 4 + dy) * side + (4 + mx) * 4, 25, 4);
                }
            }
        }
    }
    return side;
}

int main(void) {
    // The code reads, so the checks below mean something, and decoding it
    // survives an allocation failing at each point in turn.
    {
        uint8_t *g = malloc(116 * 116);
        int side = draw_code(g);
        qrio_t *q = qrio_create(side, side);
        qrio_result_t r;
        if (q == NULL || qrio_scan(q, g, (size_t)side * side, QRIO_EVERY_BYTE) != 1
            || qrio_decode(q, 0, &r) != 0 || r.length != 16 || memcmp(r.payload, "0123456789012345", 16) != 0) {
            fprintf(stderr, "the numeric code didn't read\n");
            return 1;
        }
        int saw_memory = 0;
        for (long fail = 0; fail < 12; fail++) {
            fail_after = fail;
            int err = qrio_decode(q, 0, &r);
            fail_after = -1;
            if (err == QRIO_E_MEMORY) {
                saw_memory = 1;
            } else if (err != 0 || r.length != 16) {
                fprintf(stderr, "decode with allocation %ld failing: %d\n", fail, err);
                return 1;
            }
        }
        if (!saw_memory) {
            fprintf(stderr, "no allocation failure reached the decoder\n");
            return 1;
        }
        for (int i = 0; i < 300; i++) {   // damaged copies
            uint8_t *d = malloc((size_t)side * side);
            memcpy(d, g, (size_t)side * side);
            for (int k = 0; k < 1 + i * 8; k++) {
                d[next() % ((size_t)side * side)] = (uint8_t)next();
            }
            use(q, d, (size_t)side * side, QRIO_EVERY_BYTE);
            free(d);
        }
        qrio_destroy(q);
        free(g);
    }
    int runs = 0;
    // Bad sizes never reach the allocator.
    if (qrio_check_size(0, 5) == 0 || qrio_check_size(16384, 1) == 0 || qrio_check_size(16383, 16383) == 0
        || qrio_check_size(-1, 5) == 0 || qrio_check_size(16383, 4096) != 0) {
        fprintf(stderr, "size checks\n");
        return 1;
    }
    // Every allocation in turn failing, for create, resize and a scan of a busy picture.
    for (long fail = 0; fail < 40; fail++) {
        for (int step = 0; step < 3; step++) {
            fail_after = -1;
            int w = 120, h = 100;
            uint8_t *img = malloc((size_t)w * h);
            make(img, w, h);
            fail_after = step == 0 ? fail : -1;
            qrio_t *q = qrio_create(w, h);
            fail_after = -1;
            if (q != NULL) {
                fail_after = step == 1 ? fail : -1;
                int r = qrio_resize(q, w + 8, h - 8);
                if (r != 0 && (qrio_width(q) != w || qrio_height(q) != h)) {
                    fprintf(stderr, "a failed resize changed the size\n");
                    return 1;
                }
                fail_after = -1;
                int cw = qrio_width(q), ch = qrio_height(q);
                uint8_t *pic = calloc((size_t)cw * ch, 1);
                make(pic, cw, ch);
                fail_after = step == 2 ? fail : -1;
                use(q, pic, (size_t)cw * ch, QRIO_EVERY_BYTE);
                fail_after = -1;
                free(pic);
                qrio_destroy(q);
            }
            free(img);
            runs++;
        }
    }
    // Random pictures, every format, short and long buffers, resizing between.
    qrio_t *q = qrio_create(64, 48);
    for (int i = 0; i < 400; i++) {
        int w = 1 + (int)(next() % 90), h = 1 + (int)(next() % 90);
        if (qrio_resize(q, w, h) != 0) {
            return 1;
        }
        int policy = policies[next() % (sizeof policies / sizeof policies[0])];
        size_t need = (size_t)w * h * 2;
        size_t len = need + (next() % 4 == 0 ? 0 : next() % 8) - (next() % 5 == 0 ? 3 : 0);
        uint8_t *buf = malloc(len + 1);
        if (next() % 2) {
            make(buf, w, h);
            for (size_t k = (size_t)w * h; k < len; k++) {
                buf[k] = (uint8_t)next();
            }
        } else {
            for (size_t k = 0; k < len; k++) {
                buf[k] = (uint8_t)next();
            }
        }
        // An odd start address, so 16-bit reads can't assume alignment.
        uint8_t *odd = malloc(len + 2);
        memcpy(odd + 1, buf, len);
        use(q, odd + 1, len, policy);
        use(q, buf, len, policy);
        free(odd);
        free(buf);
        runs++;
    }
    qrio_destroy(q);
    qrio_destroy(NULL);
    if (live != 0) {
        fprintf(stderr, "%ld blocks not freed\n", live);
        return 1;
    }
    printf("fuzz_core: %d runs, every allocation failed in turn, nothing leaked\n", runs);
    return 0;
}
