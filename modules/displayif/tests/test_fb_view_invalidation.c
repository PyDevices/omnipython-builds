// SPDX-License-Identifier: MIT
// displayif_invalidate_fb_views: detaching borrowed bytearray_by_ref views.
//
//   cc -Wall -Wextra -Werror -I src/include -o /tmp/t tests/test_fb_view_invalidation.c && /tmp/t

#include <assert.h>
#include <stdint.h>
#include <stdio.h>

// Stand-in for MicroPython's mp_obj_array_t / mp_obj_t layout (py/objarray.h),
// so the inline helper compiles and runs on the host with a C compiler alone.
#define DISPLAYIF_FB_VIEW_HOST_TEST 1

typedef void *mp_obj_t;
#define MP_OBJ_NULL ((mp_obj_t)0)
#define MP_OBJ_TO_PTR(o) (o)
#define MP_OBJ_FROM_PTR(p) ((mp_obj_t)(p))

typedef struct {
    const void *type;
} mp_obj_base_t;

#define MP_OBJ_ARRAY_FREE_SIZE_BITS (8 * sizeof(size_t) - 8)

typedef struct _mp_obj_array_t {
    mp_obj_base_t base;
    size_t typecode : 8;
    size_t free : MP_OBJ_ARRAY_FREE_SIZE_BITS;
    size_t len;
    void *items;
} mp_obj_array_t;

#include "displayif/fb_view.h"

int main(void) {
    uint8_t fb0[64] = {0};
    uint8_t fb1[64] = {0};
    mp_obj_array_t arr0 = {{NULL}, 0x81, 4, sizeof(fb0), fb0};
    mp_obj_array_t arr1 = {{NULL}, 0x81, 0, sizeof(fb1), fb1};
    mp_obj_t views[3] = {MP_OBJ_FROM_PTR(&arr0), MP_OBJ_NULL, MP_OBJ_FROM_PTR(&arr1)};

    displayif_invalidate_fb_views(views, 3);

    // Every previously live view is detached and empty; every slot is cleared.
    assert(arr0.len == 0);
    assert(arr0.free == 0);
    assert(arr0.items == NULL);
    assert(arr1.len == 0);
    assert(arr1.free == 0);
    assert(arr1.items == NULL);
    assert(views[0] == MP_OBJ_NULL);
    assert(views[1] == MP_OBJ_NULL);
    assert(views[2] == MP_OBJ_NULL);

    // Idempotent: a second call (e.g. finaliser after deinit) is a safe no-op.
    displayif_invalidate_fb_views(views, 3);
    assert(views[0] == MP_OBJ_NULL);
    assert(views[2] == MP_OBJ_NULL);

    printf("fb_view invalidation ok\n");
    return 0;
}
