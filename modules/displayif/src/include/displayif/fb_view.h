// SPDX-License-Identifier: MIT
// Invalidate borrowed bytearray_by_ref views before freeing panel buffers.
//
// Direct painters (LVGL DIRECT, etc.) keep references to the bytearrays that
// framebuffers() returns. Detaching those views before freeing the backing
// memory leaves len(view) == 0 and items == NULL with no allocation, so it is
// safe from deinit(), idempotent constructors, and soft-reset finalisers.

#ifndef DISPLAYIF_FB_VIEW_H
#define DISPLAYIF_FB_VIEW_H

#include <stddef.h>

#ifndef DISPLAYIF_FB_VIEW_HOST_TEST
#include "py/obj.h"
#include "py/objarray.h"
#endif

static inline void displayif_invalidate_fb_views(mp_obj_t *views, size_t count) {
    for (size_t i = 0; i < count; i++) {
        if (views[i] != MP_OBJ_NULL) {
            mp_obj_array_t *arr = (mp_obj_array_t *)MP_OBJ_TO_PTR(views[i]);
            arr->len = 0;
            arr->free = 0;
            arr->items = NULL;
            views[i] = MP_OBJ_NULL;
        }
    }
}

#endif /* DISPLAYIF_FB_VIEW_H */
