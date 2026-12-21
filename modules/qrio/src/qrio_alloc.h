// qrio's allocator hooks, for quirc. The host (the MicroPython module, the
// CPython extension, a test) defines these two functions; quirc reaches them
// through the QUIRC_* hooks that its fork provides, so nothing here calls the
// C library's malloc. qrio_alloc() returns NULL when it has no memory, and
// quirc and qrio_core.c handle that. Memory it returns need not be zeroed.
//
// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#ifndef QRIO_ALLOC_H
#define QRIO_ALLOC_H

#include <stddef.h>

void *qrio_alloc(size_t size);
void qrio_free(void *ptr);

// Zeroed memory, with the multiplication checked: NULL when it overflows.
void *qrio_calloc(size_t count, size_t size);

#endif
