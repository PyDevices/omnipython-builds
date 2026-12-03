// Calls the firmware build makes that a native .mpy can't link to, routed
// through what a native module can reach: builtins by name, and the function
// table MicroPython hands every native module. Native build only.
// SPDX-License-Identifier: MIT

#ifndef PNGIO_NATMOD_SHIMS_H
#define PNGIO_NATMOD_SHIMS_H

#include <stdarg.h>

#define mp_call_function_0(fun) (mp_call_function_n_kw((fun), 0, 0, NULL))

// open(path, "rb") through the builtin, and close() through the method.
static inline mp_obj_t pngio_natmod_open(size_t n_args, const mp_obj_t *args, mp_map_t *kw) {
    (void)kw;
    return mp_call_function_n_kw(mp_load_global(MP_QSTR_open), n_args, 0, args);
}
#define mp_builtin_open pngio_natmod_open
static inline mp_obj_t pngio_natmod_stream_close(mp_obj_t f) {
    return mp_call_function_n_kw(mp_load_attr(f, MP_QSTR_close), 0, 0, NULL);
}
#define mp_stream_close pngio_natmod_stream_close

// A formatted message, built on the GC heap and raised.
typedef struct {
    char *buf;
    size_t len, alloc;
} pngio_natmod_text_t;

static void pngio_natmod_text_strn(void *data, const char *s, size_t n) {
    pngio_natmod_text_t *t = data;
    if (t->len + n > t->alloc) {
        size_t grow = t->alloc * 2 > t->len + n ? t->alloc * 2 : t->len + n;
        t->buf = m_renew(char, t->buf, t->alloc, grow);
        t->alloc = grow;
    }
    memcpy(t->buf + t->len, s, n);
    t->len += n;
}

static inline MP_NORETURN void pngio_natmod_raise_msg_varg(const mp_obj_type_t *type, const char *fmt, ...) {
    pngio_natmod_text_t t = { m_new(char, 64), 0, 64 };
    mp_print_t print = { &t, pngio_natmod_text_strn };
    va_list ap;
    va_start(ap, fmt);
    mp_fun_table.vprintf_(&print, fmt, ap);
    va_end(ap);
    mp_obj_t msg = mp_obj_new_str(t.buf, t.len);
    nlr_raise(mp_call_function_n_kw(MP_OBJ_FROM_PTR(type), 1, 0, &msg));
}
#define mp_raise_msg_varg(type, fmt, ...) pngio_natmod_raise_msg_varg((type), (fmt), __VA_ARGS__)

#endif // PNGIO_NATMOD_SHIMS_H
