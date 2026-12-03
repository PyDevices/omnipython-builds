// Settings for every file of the native .mpy build, included ahead of each.
// SPDX-License-Identifier: MIT

// The native module carries its own copy of uzlib's inflate.
#define MICROPY_PY_DEFLATE (1)

// Zeroed data is global in a native module: it can't be static.
#define PNGIO_BSS

#include "py/dynruntime.h"
#include "natmod_shims.h"
