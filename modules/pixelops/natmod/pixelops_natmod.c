// SPDX-License-Identifier: MIT

#define mp_type_OSError (*(const mp_obj_type_t *)MP_OBJ_TO_PTR(mp_load_global(MP_QSTR_OSError)))
#include "../src/mod_pixelops.c"
#include "natmod_init.c"
