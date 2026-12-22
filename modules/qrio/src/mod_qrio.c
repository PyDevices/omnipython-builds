// qrio for MicroPython: read QR codes from a camera picture, after
// CircuitPython's qrio.
//
//   decoder = qrio.QRDecoder(width, height)
//   for info in decoder.decode(frame, qrio.PixelPolicy.RGB565):
//       print(info.payload)
//
// The engine is qrio_core.c over quirc. This file is the MicroPython in the
// module: the class, the argument checks and the allocator.
//
// A port of CircuitPython's shared-bindings/qrio:
//   Copyright (c) 2021 Jeff Epler, MIT License
//
// SPDX-License-Identifier: MIT

#include <stdlib.h>
#include <string.h>

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
#include "py/gc.h"
#endif
#include "py/obj.h"
#include "py/objstr.h"
#include "py/objtuple.h"
#include "py/runtime.h"

#include "qrio_alloc.h"
#include "qrio_core.h"

// Native qstrs are assigned at import, so argument and field tables that
// contain them need automatic storage.
#if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
#define QRIO_QSTR_TABLE const
#else
#define QRIO_QSTR_TABLE static const
#endif

// Keep pointers at the start of GC allocations so the collector can follow
// the decoder's pointers. The engine unwinds partial allocations on failure.
void *qrio_alloc(size_t size) {
    #if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
    return m_malloc_maybe(size);
    #elif MICROPY_ENABLE_GC
    return gc_alloc(size, 0);
    #else
    return malloc(size);
    #endif
}

void qrio_free(void *ptr) {
    #if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
    if (ptr != NULL) {
        m_free(ptr);
    }
    #elif MICROPY_ENABLE_GC
    if (ptr != NULL) {
        gc_free(ptr);
    }
    #else
    free(ptr);
    #endif
}

typedef struct {
    mp_obj_base_t base;
    qrio_t *q;               // NULL once deinited
} qrio_decoder_obj_t;

static MP_NORETURN void qrio_raise(int err) {
    switch (err) {
        case QRIO_E_MEMORY:
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("qrio: out of memory"));
        case QRIO_E_SIZE:
            mp_raise_ValueError(MP_ERROR_TEXT("width and height must each be 1 to 16383, and no more than 67108864 pixels in all"));
        case QRIO_E_POLICY:
            mp_raise_ValueError(MP_ERROR_TEXT("unknown pixel_policy"));
        case QRIO_E_SHORT:
            mp_raise_msg(&mp_type_IndexError, MP_ERROR_TEXT("buffer is smaller than width * height pixels"));
        default:
            mp_raise_ValueError(MP_ERROR_TEXT("qrio: error"));
    }
}

static qrio_t *qrio_live(mp_obj_t self_in) {
    qrio_decoder_obj_t *self = MP_OBJ_TO_PTR(self_in);
    if (self->q == NULL) {
        mp_raise_ValueError(MP_ERROR_TEXT("Object has been deinitialized and can no longer be used. Create a new object."));
    }
    return self->q;
}

// Every supported dimension fits in a tagged small int.
static long qrio_dimension(mp_obj_t o) {
    if (mp_obj_is_small_int(o)) {
        return MP_OBJ_SMALL_INT_VALUE(o);
    }
    if (mp_obj_is_int(o)) {
        qrio_raise(QRIO_E_SIZE);
    }
    return mp_obj_get_int(o);
}

static mp_obj_t qrio_decoder_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args_in) {
    enum { ARG_width, ARG_height };
    QRIO_QSTR_TABLE mp_arg_t allowed_args[] = {
        { MP_QSTR_width, MP_ARG_OBJ | MP_ARG_REQUIRED, {.u_obj = MP_OBJ_NULL} },
        { MP_QSTR_height, MP_ARG_OBJ | MP_ARG_REQUIRED, {.u_obj = MP_OBJ_NULL} },
    };
    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all_kw_array(n_args, n_kw, args_in, MP_ARRAY_SIZE(allowed_args), allowed_args, args);

    long width = qrio_dimension(args[ARG_width].u_obj);
    long height = qrio_dimension(args[ARG_height].u_obj);
    int err = qrio_check_size(width, height);
    if (err != 0) {
        qrio_raise(err);
    }
    qrio_decoder_obj_t *self = mp_obj_malloc(qrio_decoder_obj_t, type);
    self->q = NULL;
    qrio_t *q = qrio_create((int)width, (int)height);
    if (q == NULL) {
        qrio_raise(QRIO_E_MEMORY);
    }
    self->q = q;
    return MP_OBJ_FROM_PTR(self);
}

// The five encodings of the second argument, which CircuitPython names
// qrio.PixelPolicy.*. They are plain numbers here: the pixel-format numbers.
static int qrio_policy_of(mp_obj_t o) {
    mp_int_t v;
    #if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
    // The native ABI's integer conversion truncates long integers. Check
    // the round trip to preserve the firmware's OverflowError.
    if (!mp_obj_is_int(o)) {
        o = mp_unary_op(MP_UNARY_OP_INT_MAYBE, o);
    }
    if (o == MP_OBJ_NULL) {
        mp_raise_TypeError(MP_ERROR_TEXT("pixel_policy must be a qrio.PixelPolicy"));
    }
    v = mp_obj_get_int(o);
    if (!mp_obj_is_small_int(o) && !mp_obj_is_true(mp_binary_op(MP_BINARY_OP_EQUAL, o, mp_obj_new_int(v)))) {
        const mp_obj_type_t *type = MP_OBJ_TO_PTR(mp_load_global(MP_QSTR_OverflowError));
        mp_raise_msg(type, MP_ERROR_TEXT("overflow converting long int to machine word"));
    }
    #else
    if (!mp_obj_get_int_maybe(o, &v)) {
        mp_raise_TypeError(MP_ERROR_TEXT("pixel_policy must be a qrio.PixelPolicy"));
    }
    #endif
    return (v < 0 || v > 1000) ? -1 : (int)v;
}

// One scan of the caller's buffer, for decode() and find(). The buffer is
// read, never written, and the engine has finished with it before this
// returns, so a camera frame is the caller's again as soon as the call is over.
static int qrio_scan_args(size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum { ARG_buffer, ARG_pixel_policy };
    QRIO_QSTR_TABLE mp_arg_t allowed_args[] = {
        { MP_QSTR_buffer, MP_ARG_OBJ | MP_ARG_REQUIRED, {.u_obj = MP_OBJ_NULL} },
        { MP_QSTR_pixel_policy, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL} },
    };
    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all(n_args - 1, pos_args + 1, kw_args, MP_ARRAY_SIZE(allowed_args), allowed_args, args);
    qrio_t *q = qrio_live(pos_args[0]);
    if (mp_obj_is_str(args[ARG_buffer].u_obj)) {
        mp_raise_TypeError(MP_ERROR_TEXT("buffer must contain pixels"));
    }
    mp_buffer_info_t bufinfo;
    mp_get_buffer_raise(args[ARG_buffer].u_obj, &bufinfo, MP_BUFFER_READ);
    int policy = QRIO_EVERY_BYTE;
    if (args[ARG_pixel_policy].u_obj != MP_OBJ_NULL) {
        policy = qrio_policy_of(args[ARG_pixel_policy].u_obj);
    }
    int n = qrio_scan(q, bufinfo.buf, bufinfo.len, policy);
    if (n < 0) {
        qrio_raise(n);
    }
    return n;
}

static mp_obj_t qrio_attrtuple(const qstr *fields, size_t n, mp_obj_t *items) {
    #if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
    // Stock v1.29 uses an attrtuple for sys.implementation. Use its type
    // and keep the field names in the same allocation as the result.
    mp_obj_t sys = mp_import_name(MP_QSTR_sys, mp_const_none, MP_OBJ_NEW_SMALL_INT(0));
    const mp_obj_type_t *type = mp_obj_get_type(mp_load_attr(sys, MP_QSTR_implementation));
    if (type == &mp_type_tuple) {
        return mp_obj_new_tuple(n, items);
    }
    if (type->name != MP_QSTR_tuple || MP_OBJ_TYPE_HAS_SLOT(type, make_new)
        || !MP_OBJ_TYPE_HAS_SLOT(type, attr)
        || MP_OBJ_TYPE_GET_SLOT_OR_NULL(type, iter) != MP_OBJ_TYPE_GET_SLOT(&mp_type_tuple, iter)) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("unexpected sys.implementation type"));
    }
    mp_obj_tuple_t *tuple = mp_obj_malloc_helper(
        sizeof(*tuple) + (n + 1) * sizeof(mp_obj_t) + n * sizeof(qstr), type);
    tuple->len = n;
    memcpy(tuple->items, items, n * sizeof(mp_obj_t));
    qstr *names = (qstr *)&tuple->items[n + 1];
    memcpy(names, fields, n * sizeof(qstr));
    tuple->items[n] = MP_OBJ_FROM_PTR(names);
    return MP_OBJ_FROM_PTR(tuple);
    #elif MICROPY_PY_ATTRTUPLE
    return mp_obj_new_attrtuple(fields, n, items);
    #else
    return mp_obj_new_tuple(n, items);
    #endif
}

static mp_obj_t qrio_decoder_decode(size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    int n = qrio_scan_args(n_args, pos_args, kw_args);
    qrio_t *q = qrio_live(pos_args[0]);
    mp_obj_t list = mp_obj_new_list(0, NULL);
    for (int i = 0; i < n; i++) {
        qrio_result_t r;
        int err = qrio_decode(q, i, &r);
        if (err == QRIO_E_MEMORY) {
            qrio_raise(err);
        }
        if (err != 0) {
            continue;       // found but unreadable: left out, as CircuitPython does
        }
        mp_obj_t items[2];
        items[0] = mp_obj_new_bytes(r.payload, r.length);
        const char *name = r.eci ? qrio_eci_name(r.eci) : NULL;
        if (r.eci == 0) {
            items[1] = mp_const_none;
        } else if (name != NULL) {
            items[1] = mp_obj_new_str(name, strlen(name));
        } else {
            items[1] = mp_obj_new_int_from_uint(r.eci);
        }
        QRIO_QSTR_TABLE qstr fields[] = { MP_QSTR_payload, MP_QSTR_data_type };
        mp_obj_list_append(list, qrio_attrtuple(fields, 2, items));
    }
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_KW(qrio_decoder_decode_obj, 1, qrio_decoder_decode);

static mp_obj_t qrio_decoder_find(size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    int n = qrio_scan_args(n_args, pos_args, kw_args);
    qrio_t *q = qrio_live(pos_args[0]);
    mp_obj_t list = mp_obj_new_list(0, NULL);
    for (int i = 0; i < n; i++) {
        qrio_position_t p;
        if (qrio_position(q, i, &p) != 0) {
            continue;
        }
        mp_obj_t items[9];
        for (int k = 0; k < 4; k++) {
            items[2 * k] = MP_OBJ_NEW_SMALL_INT(p.x[k]);
            items[2 * k + 1] = MP_OBJ_NEW_SMALL_INT(p.y[k]);
        }
        items[8] = MP_OBJ_NEW_SMALL_INT(p.size);
        QRIO_QSTR_TABLE qstr fields[] = {
            MP_QSTR_top_left_x, MP_QSTR_top_left_y, MP_QSTR_top_right_x, MP_QSTR_top_right_y,
            MP_QSTR_bottom_right_x, MP_QSTR_bottom_right_y, MP_QSTR_bottom_left_x, MP_QSTR_bottom_left_y,
            MP_QSTR_size,
        };
        mp_obj_list_append(list, qrio_attrtuple(fields, 9, items));
    }
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_KW(qrio_decoder_find_obj, 1, qrio_decoder_find);

// deinit(): give the decoder's memory back at once, instead of at the next
// garbage collection.
static mp_obj_t qrio_decoder_deinit(mp_obj_t self_in) {
    qrio_decoder_obj_t *self = MP_OBJ_TO_PTR(self_in);
    qrio_t *q = self->q;
    self->q = NULL;
    qrio_destroy(q);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(qrio_decoder_deinit_obj, qrio_decoder_deinit);

static mp_obj_t qrio_decoder___exit__(size_t n_args, const mp_obj_t *args) {
    (void)n_args;
    return qrio_decoder_deinit(args[0]);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(qrio_decoder___exit___obj, 4, 4, qrio_decoder___exit__);

// width and height, readable and writable. Writing one resizes the decoder.
static void qrio_decoder_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    if (attr != MP_QSTR_width && attr != MP_QSTR_height) {
        if (dest[0] == MP_OBJ_NULL) {
            dest[1] = MP_OBJ_SENTINEL;      // not ours: look in the methods
        }
        return;
    }
    qrio_t *q = qrio_live(self_in);
    if (dest[0] == MP_OBJ_NULL) {
        dest[0] = MP_OBJ_NEW_SMALL_INT(attr == MP_QSTR_width ? qrio_width(q) : qrio_height(q));
    } else if (dest[1] != MP_OBJ_NULL) {
        long v = qrio_dimension(dest[1]);
        long w = attr == MP_QSTR_width ? v : qrio_width(q);
        long h = attr == MP_QSTR_width ? qrio_height(q) : v;
        int err = qrio_check_size(w, h);
        if (err == 0) {
            err = qrio_resize(q, (int)w, (int)h);
        }
        if (err != 0) {
            qrio_raise(err);
        }
        dest[0] = MP_OBJ_NULL;              // done
    }
}

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t qrio_decoder_locals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_decode), MP_ROM_PTR(&qrio_decoder_decode_obj) },
    { MP_ROM_QSTR(MP_QSTR_find), MP_ROM_PTR(&qrio_decoder_find_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&qrio_decoder_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR___enter__), MP_ROM_PTR(&mp_identity_obj) },
    { MP_ROM_QSTR(MP_QSTR___exit__), MP_ROM_PTR(&qrio_decoder___exit___obj) },
};
static MP_DEFINE_CONST_DICT(qrio_decoder_locals, qrio_decoder_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    qrio_decoder_type,
    MP_QSTR_QRDecoder,
    MP_TYPE_FLAG_NONE,
    make_new, qrio_decoder_make_new,
    attr, qrio_decoder_attr,
    locals_dict, &qrio_decoder_locals
    );

// qrio.PixelPolicy: a class of numbers, never instantiated.
static const mp_rom_map_elem_t qrio_policy_locals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_EVERY_BYTE), MP_ROM_INT(QRIO_EVERY_BYTE) },
    { MP_ROM_QSTR(MP_QSTR_EVEN_BYTES), MP_ROM_INT(QRIO_EVEN_BYTES) },
    { MP_ROM_QSTR(MP_QSTR_ODD_BYTES), MP_ROM_INT(QRIO_ODD_BYTES) },
    { MP_ROM_QSTR(MP_QSTR_RGB565), MP_ROM_INT(QRIO_RGB565) },
    { MP_ROM_QSTR(MP_QSTR_RGB565_SWAPPED), MP_ROM_INT(QRIO_RGB565_SWAPPED) },
};
static MP_DEFINE_CONST_DICT(qrio_policy_locals, qrio_policy_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    qrio_policy_type,
    MP_QSTR_PixelPolicy,
    MP_TYPE_FLAG_NONE,
    locals_dict, &qrio_policy_locals
    );

// qrio.__revision__: which qrio this firmware was built from (git describe,
// passed by the build; "unknown" with no git).
#ifndef QRIO_REVISION
#define QRIO_REVISION "unknown"
#endif
static const MP_DEFINE_STR_OBJ(qrio_revision_obj, QRIO_REVISION);

static const mp_rom_map_elem_t qrio_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_qrio) },
    { MP_ROM_QSTR(MP_QSTR___revision__), MP_ROM_PTR(&qrio_revision_obj) },
    { MP_ROM_QSTR(MP_QSTR_QRDecoder), MP_ROM_PTR(&qrio_decoder_type) },
    { MP_ROM_QSTR(MP_QSTR_PixelPolicy), MP_ROM_PTR(&qrio_policy_type) },
};
static MP_DEFINE_CONST_DICT(qrio_module_globals, qrio_module_globals_table);

const mp_obj_module_t qrio_user_cmodule = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&qrio_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_qrio, qrio_user_cmodule);
#endif
