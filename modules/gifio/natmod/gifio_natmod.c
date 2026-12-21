// gifio as a native .mpy module: the firmware build's binding in one
// translation unit, with its tables filled in at load time by the generated
// init. The engine (gifio_core.c) and the decoder (gif.c) are built beside it
// unchanged.
// SPDX-License-Identifier: MIT

#include "../src/mod_gifio.c"

#include "natmod_init.c"
