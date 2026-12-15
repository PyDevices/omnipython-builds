// SPDX-License-Identifier: MIT

// The native module carries its own copy of uzlib's inflate.
#define MICROPY_PY_DEFLATE (1)

// LVGL's decoder is available in the firmware build.
#define PNGIO_LVGL_DECODER (0)

// Native modules need global symbols for zero-initialized data.
#define PNGIO_BSS
