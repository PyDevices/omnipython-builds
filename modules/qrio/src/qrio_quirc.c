// quirc, built as one translation unit with this module's allocator and its
// small-stack mode: the decoder's 8.9 KB work area comes from the heap, not
// from the stack of whatever task called it.
//
// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#include "qrio_alloc.h"
#include "qrio_quirc.h"

#define QUIRC_MALLOC(x) qrio_alloc((x))
#define QUIRC_CALLOC(x, y) qrio_calloc((x), (y))
#define QUIRC_FREE(x) qrio_free((x))
#define QUIRC_SMALL_STACK 1

#include "../third_party/quirc/quirc.c"
#include "../third_party/quirc/identify.c"
#include "../third_party/quirc/decode.c"
#include "../third_party/quirc/version_db.c"
