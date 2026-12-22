// SPDX-License-Identifier: MIT

#include "../src/mod_qrio.c"

#define mpy_init qrio_init_tables
#include "natmod_init.c"
#undef mpy_init

// The loader roots native BSS, but the qstr table belongs to the module
// context. A decoder or class can outlive the module's sys.modules entry.
const uint16_t *volatile qrio_native_qstrs;

mp_obj_t mpy_init(mp_obj_fun_bc_t *self, size_t n_args, size_t n_kw, mp_obj_t *args) {
    qrio_native_qstrs = mp_native_qstr_table;
    // An .mpy header doesn't record the object representation, and this file is
    // built for representation A. The runtime encodes these two objects its own
    // way, and the tests on them are the ones compiled into this file.
    if (!mp_obj_is_qstr(MP_OBJ_NEW_QSTR(MP_QSTR_qrio))
        || mp_obj_new_int(1) != MP_OBJ_NEW_SMALL_INT(1)) {
        mp_raise_msg(mp_load_global(MP_QSTR_ImportError),
            "qrio.mpy needs object representation A");
    }
    return qrio_init_tables(self, n_args, n_kw, args);
}
