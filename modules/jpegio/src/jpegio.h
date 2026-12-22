// SPDX-License-Identifier: MIT
// jpegio's C API, for other native modules that have pixels to encode.
#ifndef JPEGIO_H
#define JPEGIO_H

#include "../../module_api_head.h"

#include <stdbool.h>
#include <stddef.h>

#include "py/obj.h"

// 1 when this is built as a native .mpy (natmod/). Firmware builds compile with
// -Werror=undef, so the interpreter's own flag is tested only through this.
#if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
#define JPEGIO_NATIVE 1
#else
#define JPEGIO_NATIVE 0
#endif

// encode()'s format= values, also jpegio.RGB565 and jpegio.GS8: framebuf's
// numbers, so framebuf.RGB565 and framebuf.GS8 mean the same here.
#define JPEGIO_FORMAT_RGB565 1
#define JPEGIO_FORMAT_GS8 6

// Encodes width x height pixels, rows `stride` bytes apart, to a JPEG bytes
// object. RGB565 is native byte order unless swap. quality is 1..100;
// subsample picks 4:2:0 over 4:4:4. hardware: -1 uses the chip's JPEG engine
// when it has one, 0 never, 1 insists (OSError where there is none). exact
// false lets the ESP32-P4's engine read RGB565 itself, from the buffer when it
// can: several times faster on a large frame, but the engine widens by
// zero-filling, so full red and blue come out 7 levels dark (248, not 255);
// exact widens in software first, as a display does. *used_hw, if given, says
// which ran. Raises ValueError on bad arguments.
mp_obj_t jpegio_encode(const void *pixels, size_t len, int width, int height, size_t stride,
    int format, bool swap, int quality, bool subsample, int hardware, bool exact, bool *used_hw);

#define JPEGIO_API_VERSION 1
typedef struct {
    module_api_head_t head;
    __typeof__(&jpegio_encode) encode;
} jpegio_api_t;

#endif
