// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// Chipmunk's allocator: a failed allocation raises MemoryError instead of
// returning NULL, and Chipmunk reserves storage before it changes a space, so
// the space is still usable afterwards.

#ifndef PYMUNK_ALLOC_H
#define PYMUNK_ALLOC_H

#include <stddef.h>
#include <stdlib.h>

#include "py/nlr.h"

#define PYMUNK_RESERVE (1)

void *pymunk_calloc(size_t count, size_t size);
void *pymunk_realloc(void *ptr, size_t size);

#define cpcalloc pymunk_calloc
#define cprealloc pymunk_realloc

#ifdef PYMUNK_FAULT_INJECT
void pymunk_free(void *ptr);
#define cpfree pymunk_free
#endif

// Finish constructing an object that already owns native memory.
#define PYMUNK_INIT_OR_CLEANUP(init, cleanup) do { \
    nlr_buf_t nlr; \
    if (nlr_push(&nlr) == 0) { \
        init; \
        nlr_pop(); \
    } else { \
        cleanup; \
        nlr_jump(nlr.ret_val); \
    } \
} while (0)

#endif
