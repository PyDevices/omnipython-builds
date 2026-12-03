// pngio as a native .mpy module: the firmware build's binding and MicroPython's
// uzlib inflate in one translation unit, with the binding's tables filled in
// at load time by the generated init. The engine (pngio_core.c) is built
// beside it unchanged.
// SPDX-License-Identifier: MIT

#include "../src/mod_pngio.c"

// What stock firmware's deflate module compiles in for decompression, the way
// MicroPython's own native deflate example does it.
#include "lib/uzlib/tinflate.c"
#include "lib/uzlib/header.c"
#include "lib/uzlib/adler32.c"
#include "lib/uzlib/crc32.c"

#include "natmod_init.c"
