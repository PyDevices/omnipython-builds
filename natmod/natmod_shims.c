// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT
//
// The MicroPython functions the modules call that a native module
// isn't handed. natmod_prefix.h points the usual names here, and only the ones
// a module uses are linked into it.

#include "natmod_prefix.h"

// Native .mpy BSS is zeroed at load and rooted for this VM's lifetime.
mp_obj_t natmod_builtins;

mp_obj_t natmod_load_builtin(qstr name) {
    if (natmod_builtins == MP_OBJ_NULL) {
        natmod_builtins = mp_import_name(MP_QSTR_builtins, mp_const_none, MP_OBJ_NEW_SMALL_INT(0));
    }
    return mp_load_attr(natmod_builtins, name);
}

MP_NORETURN void natmod_malloc_fail(size_t num_bytes) {
    (void)num_bytes;
    const mp_obj_type_t *type = MP_OBJ_TO_PTR(natmod_load_builtin(MP_QSTR_MemoryError));
    mp_raise_msg(type, MP_ERROR_TEXT("memory allocation failed"));
}

void *natmod_realloc_checked(void *ptr, size_t num_bytes, bool allow_move) {
    ptr = m_realloc_maybe(ptr, num_bytes, allow_move);
    if (ptr == NULL && num_bytes != 0) {
        m_malloc_fail(num_bytes);
    }
    return ptr;
}

void *natmod_obj_malloc_helper(size_t num_bytes, const mp_obj_type_t *type) {
    mp_obj_base_t *base = m_malloc(num_bytes);
    base->type = type;
    return base;
}

mp_obj_t natmod_open(size_t n_args, const mp_obj_t *args, mp_map_t *kw) {
    if (kw != NULL && kw->used != 0) {
        mp_raise_TypeError(MP_ERROR_TEXT("open shim requires positional arguments"));
    }
    return mp_call_function_n_kw(natmod_load_builtin(MP_QSTR_open), n_args, 0, args);
}

mp_obj_t natmod_stream_close(mp_obj_t stream) {
    return mp_call_function_0(mp_load_attr(stream, MP_QSTR_close));
}

#if MICROPY_PY_BUILTINS_SLICE
void natmod_slice_indices(mp_obj_t slice, mp_int_t len, mp_bound_slice_t *out) {
    mp_obj_t dest[3];
    mp_load_method(slice, MP_QSTR_indices, dest);
    dest[2] = mp_obj_new_int(len);
    mp_obj_t result = mp_call_method_n_kw(1, 0, dest);
    mp_obj_t items[3];
    mp_fun_table.unpack_sequence(result, 3, items);
    out->start = mp_obj_get_int(items[2]);
    out->stop = mp_obj_get_int(items[1]);
    out->step = mp_obj_get_int(items[0]);
}
#endif

mp_obj_t natmod_call_1(mp_obj_t fun, mp_obj_t arg) {
    return mp_call_function_n_kw(fun, 1, 0, &arg);
}

mp_obj_t natmod_call_2(mp_obj_t fun, mp_obj_t a, mp_obj_t b) {
    mp_obj_t args[2] = { a, b };
    return mp_call_function_n_kw(fun, 2, 0, args);
}

// Every key looked up here is a qstr, so equal means identical.
mp_map_elem_t *natmod_map_lookup(mp_map_t *map, mp_obj_t index, mp_map_lookup_kind_t kind) {
    (void)kind; // only ever MP_MAP_LOOKUP
    for (size_t i = 0; i < map->alloc; i++) {
        if (map->table[i].key == index) {
            return &map->table[i];
        }
    }
    return NULL;
}

// The modules only ask this of keyword arguments' names, which the interpreter
// has already made qstrs.
qstr natmod_obj_str_get_qstr(mp_obj_t o) {
    if (((mp_uint_t)o & 7) != 2) {
        mp_raise_TypeError(MP_ERROR_TEXT("not a keyword"));
    }
    return MP_OBJ_QSTR_VALUE(o);
}

void natmod_map_init_fixed_table(mp_map_t *map, size_t n, const mp_obj_t *table) {
    map->alloc = n;
    map->used = n;
    map->all_keys_are_qstrs = 1;
    map->is_fixed = 1;
    map->is_ordered = 1;
    map->table = (mp_map_elem_t *)table;
}

void natmod_obj_get_array(mp_obj_t obj, size_t *len, mp_obj_t **items) {
    const mp_obj_type_t *type = mp_obj_get_type(obj);
    if (type == &mp_type_tuple) {
        mp_obj_tuple_t *tuple = MP_OBJ_TO_PTR(obj);
        *len = tuple->len;
        *items = tuple->items;
    } else if (type == &mp_type_list) {
        mp_obj_list_t *list = MP_OBJ_TO_PTR(obj);
        *len = list->len;
        *items = list->items;
    } else {
        mp_raise_TypeError(MP_ERROR_TEXT("expected tuple/list"));
    }
}

bool natmod_obj_get_int_maybe(mp_const_obj_t arg, mp_int_t *value) {
    const mp_obj_type_t *type = mp_obj_get_type((mp_obj_t)arg);
    if (type != &mp_type_int && type != &mp_type_bool) {
        return false;
    }
    *value = mp_obj_get_int((mp_obj_t)arg);
    return true;
}

#if MICROPY_PY_BUILTINS_FLOAT
bool natmod_obj_get_float_maybe(mp_obj_t arg, mp_float_t *value) {
    const mp_obj_type_t *type = mp_obj_get_type(arg);
    if (type != &mp_type_int && type != &mp_type_float && type != &mp_type_bool) {
        return false;
    }
    *value = mp_obj_get_float(arg);
    return true;
}

#endif

void natmod_vstr_init(vstr_t *vstr, size_t alloc) {
    vstr->alloc = alloc ? alloc : 16;
    vstr->len = 0;
    vstr->buf = m_new(char, vstr->alloc);
    vstr->buf[0] = '\0';
    vstr->fixed_buf = false;
}

void natmod_vstr_add_strn(vstr_t *vstr, const char *s, size_t n) {
    size_t need = vstr->len + n + 1;
    if (need > vstr->alloc) {
        size_t grow = vstr->alloc * 2 > need ? vstr->alloc * 2 : need;
        vstr->buf = m_renew(char, vstr->buf, vstr->alloc, grow);
        vstr->alloc = grow;
    }
    memcpy(vstr->buf + vstr->len, s, n);
    vstr->len += n;
    vstr->buf[vstr->len] = '\0';
}

static void natmod_vstr_print(void *data, const char *s, size_t n) {
    natmod_vstr_add_strn(data, s, n);
}

void natmod_vstr_printf(vstr_t *vstr, const char *fmt, ...) {
    mp_print_t print = { vstr, natmod_vstr_print };
    va_list ap;
    va_start(ap, fmt);
    mp_vprintf(&print, fmt, ap);
    va_end(ap);
}

mp_obj_t natmod_new_exception_msg_vlist(const mp_obj_type_t *type, const char *fmt, va_list ap) {
    vstr_t vstr;
    natmod_vstr_init(&vstr, 64);
    mp_print_t print = { &vstr, natmod_vstr_print };
    mp_vprintf(&print, fmt, ap);
    mp_obj_t msg = mp_obj_new_str(vstr.buf, vstr.len);
    vstr_clear(&vstr);
    return mp_call_function_n_kw(MP_OBJ_FROM_PTR(type), 1, 0, &msg);
}

MP_NORETURN void natmod_raise_msg_varg(const mp_obj_type_t *type, const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    mp_obj_t exc = natmod_new_exception_msg_vlist(type, fmt, ap);
    va_end(ap);
    nlr_raise(exc);
}

void natmod_obj_print_helper(const mp_print_t *print, mp_obj_t o, mp_print_kind_t kind) {
    mp_obj_t text = mp_call_function_1(
        natmod_load_builtin(kind == PRINT_STR ? MP_QSTR_str : MP_QSTR_repr), o);
    mp_printf(print, "%s", mp_obj_str_get_str(text));
}

void natmod_vstr_init_len(vstr_t *vstr, size_t len) {
    vstr->buf = m_new(char, len + 1);
    vstr->alloc = len + 1;
    vstr->len = len;
    vstr->fixed_buf = false;
}

mp_obj_t natmod_new_bytearray(size_t n, const void *items) {
    mp_obj_t bytes = mp_obj_new_bytes((const byte *)items, n);
    return mp_call_function_1(natmod_load_builtin(MP_QSTR_bytearray), bytes);
}

mp_obj_t natmod_new_memoryview(size_t n, void *items) {
    return mp_call_function_1(natmod_load_builtin(MP_QSTR_memoryview),
        mp_obj_new_bytearray_by_ref(n, items));
}

mp_uint_t natmod_stream_rw(mp_obj_t stream, void *buf, mp_uint_t size, int *errcode, byte flags) {
    const mp_stream_p_t *proto = MP_OBJ_TYPE_GET_SLOT(mp_obj_get_type(stream), protocol);
    byte *at = buf;
    mp_uint_t done = 0;
    *errcode = 0;
    while (done < size) {
        mp_uint_t n = (flags & MP_STREAM_RW_WRITE)
            ? proto->write(stream, at + done, size - done, errcode)
            : proto->read(stream, at + done, size - done, errcode);
        if (n == MP_STREAM_ERROR) {
            return done;
        }
        if (n == 0 || (flags & MP_STREAM_RW_ONCE)) {
            return done + n;
        }
        done += n;
    }
    return done;
}

mp_off_t natmod_stream_seek(mp_obj_t stream, mp_off_t offset, int whence, int *errcode) {
    const mp_stream_p_t *proto = MP_OBJ_TYPE_GET_SLOT(mp_obj_get_type(stream), protocol);
    struct mp_stream_seek_t seek = { .offset = offset, .whence = whence };
    if (proto->ioctl(stream, MP_STREAM_SEEK, (uintptr_t)&seek, errcode) == MP_STREAM_ERROR) {
        return (mp_off_t)-1;
    }
    return seek.offset;
}

// What CircuitPython's named tuples call in MicroPython, under its own names.
size_t mp_obj_namedtuple_find_field(const mp_obj_namedtuple_type_t *type, qstr name) {
    for (size_t i = 0; i < type->n_fields; i++) {
        if (type->fields[i] == name) {
            return i;
        }
    }
    return (size_t)-1;
}

void mp_obj_attrtuple_print_helper(const mp_print_t *print, const qstr *fields, mp_obj_tuple_t *o) {
    for (size_t i = 0; i < o->len; i++) {
        mp_printf(print, "%s%q=", i ? ", " : "(", fields[i]);
        mp_obj_print_helper(print, o->items[i], PRINT_REPR);
    }
    mp_print_str(print, ")");
}

static mp_obj_t natmod_identity(mp_obj_t self) {
    return self;
}
MP_DEFINE_CONST_FUN_OBJ_1(natmod_identity_obj, natmod_identity);

// A native module can't read the interpreter's stack limit. mp_iternext checks
// the stack before it calls a type's iternext, so an iterator that asks for its
// own next item steps down the stack with a check at every step, and the
// interpreter raises before any step passes the limit. STEP stays well inside
// the margin a port keeps below that limit (1 KB on esp32).
#define NATMOD_STACK_STEP (256)

typedef struct {
    mp_obj_base_t base;
    uintptr_t start;
    size_t bytes;
} natmod_stack_walk_t;

static mp_obj_t natmod_stack_walk_iternext(mp_obj_t self_in) {
    natmod_stack_walk_t *self = MP_OBJ_TO_PTR(self_in);
    volatile char step[NATMOD_STACK_STEP];
    step[0] = 0;
    if (self->start - (uintptr_t)&step[0] < self->bytes) {
        mp_iternext(self_in);
    }
    return step[0] == 0 ? MP_OBJ_STOP_ITERATION : mp_const_none;
}

bool natmod_stack_has(size_t bytes) {
    const mp_obj_full_type_t walk_type = {
        .base = { &mp_type_type },
        .flags = MP_TYPE_FLAG_ITER_IS_ITERNEXT,
        .name = MP_QSTR_iterator,
        .slot_index_iter = 1,
        .slots = { natmod_stack_walk_iternext },
    };
    natmod_stack_walk_t walk = { { (const mp_obj_type_t *)&walk_type }, (uintptr_t)&walk, bytes };
    nlr_buf_t nlr;
    if (nlr_push(&nlr) == 0) {
        mp_iternext(MP_OBJ_FROM_PTR(&walk));
        nlr_pop();
        return true;
    }
    return false;
}
