// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT
//
// libc and compiler runtime helpers used by native modules.

#include <stddef.h>
#include <stdint.h>

__attribute__((optimize("no-tree-loop-distribute-patterns")))
size_t strlen(const char *s) {
    const char *p = s;
    while (*p) {
        p++;
    }
    return (size_t)(p - s);
}

int memcmp(const void *a, const void *b, size_t n) {
    const unsigned char *x = a, *y = b;
    for (size_t i = 0; i < n; i++) {
        if (x[i] != y[i]) {
            return x[i] < y[i] ? -1 : 1;
        }
    }
    return 0;
}

void *memchr(const void *s, int c, size_t n) {
    const unsigned char *p = s;
    unsigned char want = (unsigned char)c;
    for (size_t i = 0; i < n; i++) {
        if (p[i] == want) {
            return (void *)(p + i);
        }
    }
    return NULL;
}

// Where the xtensa maths library reports an error. Nothing reads it.
int natmod_errno;
int *__errno(void) {
    return &natmod_errno;
}

#if defined(__xtensa__)
// Xtensa has no byte-swap instruction, so GCC turns the engine's big-endian
// reads and writes into calls to this libgcc helper. Built one byte at a time
// through a volatile, so GCC can't turn it back into a call to itself.
uint32_t __bswapsi2(uint32_t v) {
    volatile uint8_t b[4] = { (uint8_t)v, (uint8_t)(v >> 8), (uint8_t)(v >> 16), (uint8_t)(v >> 24) };
    return ((uint32_t)b[0] << 24) | ((uint32_t)b[1] << 16) | ((uint32_t)b[2] << 8) | b[3];
}
#endif
#if defined(__XTENSA__)
#include <stdint.h>

// On ESP32 boards the memmove a native module is handed copies about one byte
// every 11 cycles: a 64 x 64 RGB565 blit took 8 times longer than compiled in.
// This copy moves whole words when it can, so the row copies in blit and the
// file loaders run at the speed the firmware's own memcpy does. RISC-V and Arm
// builds keep the exported one, which is already fast there. It can't be named
// memcpy: mpy_ld sends any call by that name to the exported memmove, even when
// the module defines its own, so natmod_prefix.h points memcpy here.
typedef uint32_t __attribute__((may_alias)) natmod_u32;
typedef uint16_t __attribute__((may_alias)) natmod_u16;

__attribute__((optimize("no-tree-loop-distribute-patterns")))
void *natmod_memcpy(void *restrict dst, const void *restrict src, size_t n) {
    uint8_t *d = dst;
    const uint8_t *s = src;
    uintptr_t skew = (uintptr_t)d ^ (uintptr_t)s;
    if ((skew & 3) == 0) {
        while (n && ((uintptr_t)d & 3)) {
            *d++ = *s++;
            n--;
        }
        natmod_u32 *dw = (natmod_u32 *)d;
        const natmod_u32 *sw = (const natmod_u32 *)s;
        for (; n >= 16; n -= 16, dw += 4, sw += 4) {
            uint32_t a = sw[0], b = sw[1], c = sw[2], e = sw[3];
            dw[0] = a;
            dw[1] = b;
            dw[2] = c;
            dw[3] = e;
        }
        for (; n >= 4; n -= 4) {
            *dw++ = *sw++;
        }
        d = (uint8_t *)dw;
        s = (const uint8_t *)sw;
    } else if ((skew & 1) == 0) {
        if (n && ((uintptr_t)d & 1)) {
            *d++ = *s++;
            n--;
        }
        natmod_u16 *dh = (natmod_u16 *)d;
        const natmod_u16 *sh = (const natmod_u16 *)s;
        for (; n >= 2; n -= 2) {
            *dh++ = *sh++;
        }
        d = (uint8_t *)dh;
        s = (const uint8_t *)sh;
    }
    while (n--) {
        *d++ = *s++;
    }
    return dst;
}
#endif
