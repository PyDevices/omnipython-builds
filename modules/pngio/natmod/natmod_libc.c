// The libc and compiler-runtime functions the engine calls that a native
// module has no copy of. Native build only.
// SPDX-License-Identifier: MIT

#include <stddef.h>
#include <stdint.h>

int memcmp(const void *a, const void *b, size_t n) {
    const unsigned char *x = a, *y = b;
    for (size_t i = 0; i < n; i++) {
        if (x[i] != y[i]) {
            return x[i] < y[i] ? -1 : 1;
        }
    }
    return 0;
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
