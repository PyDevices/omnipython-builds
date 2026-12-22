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

#define PYMUNK_RESERVE (1)

void *pymunk_calloc(size_t count, size_t size);
void *pymunk_realloc(void *ptr, size_t size);

#define cpcalloc pymunk_calloc
#define cprealloc pymunk_realloc

#endif
