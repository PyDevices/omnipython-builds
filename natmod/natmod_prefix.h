// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT
//
// Included ahead of every source in a native build. dynruntime.h routes
// MicroPython's C API through the function table a native module is handed, and
// this file adds the calls that table doesn't have.
#ifndef NATMOD_PREFIX_H
#define NATMOD_PREFIX_H

#ifndef MICROPY_PY_ARRAY
#define MICROPY_PY_ARRAY (1)
#endif
#if defined(__XTENSA_WINDOWED_ABI__) && !defined(MICROPY_NLR_SETJMP)
#define MICROPY_NLR_SETJMP (1)
#endif

#ifdef NATMOD_PATCH_TABLES
// Rewritten inline functions in MicroPython's headers can use this table.
extern const void *natmod_objs[];
#endif

#include <errno.h>
#include <math.h>
#include <stdarg.h>
#include <string.h>

#include "py/builtin.h"
#include "py/dynruntime.h"
#include "py/nlr.h"
#include "py/objnamedtuple.h"
#include "py/objtuple.h"
#include "py/stream.h"

#undef errno
extern int natmod_errno;
#define errno natmod_errno

typedef struct {
    union {
        nlr_buf_t nlr;
        #if defined(MICROPY_NLR_THUMB) && !MICROPY_NLR_SETJMP
        // Thumb modules can run on firmware that saves FP registers too.
        byte thumb_frame[offsetof(nlr_buf_t, regs) + MICROPY_NLR_NUM_REGS_ARM_THUMB_FP * sizeof(void *)];
        #endif
        struct {
            nlr_buf_t *prev;
            void *ret_val;
        };
    };
    void *pystack;
} natmod_nlr_buf_t;
#undef nlr_push
#undef nlr_pop
#define nlr_buf_t natmod_nlr_buf_t
#if MICROPY_NLR_SETJMP
#define nlr_push(b) (mp_fun_table.nlr_push(&(b)->nlr), ((int (*)(void *))mp_fun_table.setjmp_)((b)->nlr.jmpbuf))
#else
#define nlr_push(b) (mp_fun_table.nlr_push(&(b)->nlr))
#endif
#define nlr_pop() (mp_fun_table.nlr_pop())

// The native ABI uses MicroPython's representation A for qstrs.
#define MP_OBJ_QSTR_VALUE(o) (((mp_uint_t)(o)) >> 3)

#ifdef NATMOD_PATCH_TABLES
// A builder that patches static tables at import needs qstrs and constants
// as numbers and the interpreter's types as symbols it can rewrite.
// dynruntime.h asks the interpreter for these. They are the same numbers in
// every build with MicroPython's usual object layout, which is every port with
// a native module architecture this is built for, and as numbers they can be
// used in static data.
#undef MP_OBJ_NEW_QSTR
#undef MP_ROM_QSTR
#define MP_ROM_QSTR(q) ((mp_const_obj_t)((((mp_uint_t)(q)) << 3) | 2))
#define MP_OBJ_NEW_QSTR(q) ((mp_obj_t)((((mp_uint_t)(q)) << 3) | 2))
#undef mp_const_empty_tuple
#define mp_const_empty_tuple ((mp_obj_t)mp_const_empty_tuple_obj)
#undef mp_const_none
#undef mp_const_false
#undef mp_const_true
#define mp_const_none MP_OBJ_NEW_IMMEDIATE_OBJ(0)
#define mp_const_false MP_OBJ_NEW_IMMEDIATE_OBJ(1)
#define mp_const_true MP_OBJ_NEW_IMMEDIATE_OBJ(3)

#undef mp_type_type
#undef mp_type_NoneType
#undef mp_type_bool
#undef mp_type_int
#undef mp_type_str
#undef mp_type_bytes
#undef mp_type_bytearray
#undef mp_type_tuple
#undef mp_type_list
#undef mp_type_Exception
#undef mp_type_EOFError
#undef mp_type_IndexError
#undef mp_type_KeyError
#undef mp_type_NotImplementedError
#undef mp_type_RuntimeError
#undef mp_type_TypeError
#undef mp_type_ValueError

#else
// mpy_ld exports the type as a symbol so it can be used in constant data.
#undef mp_type_type
#endif

#undef MP_REGISTER_MODULE
#define MP_REGISTER_MODULE(name, module)

// On RISC-V, firmware for a chip with an FPU passes a float in a float register
// and this module doesn't. Both pass a double in the same place.
#if defined(__riscv) && MICROPY_PY_BUILTINS_FLOAT
#undef mp_obj_new_float
#undef mp_obj_get_float
#define mp_obj_new_float(f) (mp_obj_new_float_from_d((double)(f)))
#define mp_obj_get_float(o) ((mp_float_t)mp_obj_get_float_to_d((o)))
#endif

#include "natmod_shims.h"

#if defined(__XTENSA__) && defined(NATMOD_FAST_MEMCPY)
// Keep small constant-size copies inline.
void *natmod_memcpy(void *restrict dst, const void *restrict src, size_t n);
static inline __attribute__((always_inline)) void *natmod_memcpy_inline(void *dst, const void *src, size_t n) {
    if (__builtin_constant_p(n) && n <= 8) {
        return __builtin_memcpy(dst, src, n);
    }
    return natmod_memcpy(dst, src, n);
}
#define memcpy(dst, src, n) natmod_memcpy_inline(dst, src, n)
#endif

#endif // NATMOD_PREFIX_H
