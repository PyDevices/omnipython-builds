// jpegio's firmware binding as a native .mpy: the encoder and the decoder in
// one translation unit, with the tables filled in at load time by the
// generated init. TJpgDec, the encoder's engine and the hardware stubs are
// built beside it unchanged.
// SPDX-License-Identifier: MIT

// Calls the sources make that the interpreter's native-module table doesn't
// offer, in terms of ones it does.
#define mp_type_OSError (*(const mp_obj_type_t *)MP_OBJ_TO_PTR(mp_load_global(MP_QSTR_OSError)))
#define mp_obj_is_callable(o) (mp_call_function_1(mp_load_global(MP_QSTR_callable), (o)) == mp_const_true)
#define nlr_jump(o) nlr_raise(o)
#define vstr_add_strn natmod_vstr_add_strn
// natmod_vstr_add_strn keeps the text null-terminated.
#define vstr_null_terminated_str(v) ((v)->buf)
static void jpegio_vstr_print_strn(void *env, const char *str, size_t len) {
    natmod_vstr_add_strn(env, str, len);
}
#define vstr_init_print(v, alloc, print) \
    (natmod_vstr_init((v), (alloc)), (print)->data = (v), (print)->print_strn = jpegio_vstr_print_strn)

#include "../src/jpegio_enc.c"
#include "../src/jpegio.c"

#include "natmod_init.c"
