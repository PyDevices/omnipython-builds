// SPDX-License-Identifier: MIT

#include "../src/mod_pymunk.c"
#define mpy_init pymunk_init_tables
#include "natmod_init.c"
#undef mpy_init

// Native objects can outlive the module's entry in sys.modules.
const uint16_t *volatile pymunk_native_qstrs;

mp_obj_t mpy_init(mp_obj_fun_bc_t *self, size_t n_args, size_t n_kw, mp_obj_t *args) {
    pymunk_native_qstrs = mp_native_qstr_table;
    if (!mp_obj_is_qstr(MP_OBJ_NEW_QSTR(MP_QSTR_pymunk))
        || mp_obj_new_int(1) != MP_OBJ_NEW_SMALL_INT(1)) {
        mp_raise_msg(&mp_type_ImportError, "pymunk.mpy needs object representation A");
    }
    #if defined(__ARM_PCS_VFP) && defined(__ARM_FP) && (__ARM_FP & 0x4)
    const mp_float_t expected = 37.0f;
    mp_obj_t probe = mp_obj_new_float(expected);
    // Check the boxed value in firmware too. A softfp callee can leave s0
    // holding the original argument, making a round trip alone look correct.
    if (mp_obj_get_type(probe) != &mp_type_float
        || mp_binary_op(MP_BINARY_OP_EQUAL, probe, MP_OBJ_NEW_SMALL_INT(37)) != mp_const_true
        || mp_obj_get_float(probe) != expected) {
        mp_raise_msg(&mp_type_ImportError, "pymunk.mpy armv7emsp needs hard-float MicroPython firmware");
    }
    #endif
    return pymunk_init_tables(self, n_args, n_kw, args);
}

void pymunk_free(void *ptr) {
    m_free(ptr);
}

void pymunk_abort(void) {
    mp_raise_msg(&mp_type_RuntimeError, "Chipmunk assertion failed");
    __builtin_unreachable();
}

typedef struct {
    char *out;
    size_t room;
} pymunk_print_buf_t;

static void pymunk_print(void *opaque, const char *text, size_t len) {
    pymunk_print_buf_t *buf = opaque;
    size_t n = len < buf->room ? len : buf->room;
    memcpy(buf->out, text, n);
    buf->out += n;
    buf->room -= n;
}

int pymunk_vsnprintf(char *out, size_t size, const char *fmt, va_list args) {
    pymunk_print_buf_t buf = {out, size ? size - 1 : 0};
    mp_print_t print = {&buf, pymunk_print};
    int written = mp_vprintf(&print, fmt, args);
    if (size) {
        *buf.out = '\0';
    }
    return written;
}

#if defined(__x86_64__)
float atan2f(float y, float x) {
    return (float)atan2(y, x);
}
#endif
