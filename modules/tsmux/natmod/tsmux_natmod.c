// tsmux's binding with tables initialized when the native module loads.
// SPDX-License-Identifier: MIT

#include "../src/mod_tsmux.c"
#define mpy_init tsmux_generated_init
#include "natmod_init.c"
#undef mpy_init

mp_obj_t mpy_init(mp_obj_fun_bc_t *self, size_t n_args, size_t n_kw, mp_obj_t *args) {
    tsmux_generated_init(self, n_args, n_kw, args);
    mp_obj_t old_globals = mp_fun_table.swap_globals(self->context->module.globals);
    mp_store_global(MP_QSTR__standalone, mp_const_true);
    mp_fun_table.swap_globals(old_globals);
    return mp_const_none;
}
