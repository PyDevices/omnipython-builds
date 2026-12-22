// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT
//
// MicroPython calls that dynruntime.h doesn't supply. Include natmod_prefix.h.

#ifndef NATMOD_SHIMS_H
#define NATMOD_SHIMS_H

mp_obj_t natmod_load_builtin(qstr name);

#ifndef NATMOD_PATCH_TABLES
#define NATMOD_BUILTIN_TYPE(name) (*(const mp_obj_type_t *)MP_OBJ_TO_PTR(natmod_load_builtin(name)))

// Replace the dynruntime aliases that look in the calling module's globals.
#undef mp_type_int
#undef mp_type_bytes
#undef mp_type_bytearray
#undef mp_type_EOFError
#undef mp_type_IndexError
#undef mp_type_KeyError
#undef mp_type_NotImplementedError
#undef mp_type_RuntimeError
#undef mp_type_TypeError
#undef mp_type_ValueError
#define mp_type_int NATMOD_BUILTIN_TYPE(MP_QSTR_int)
#define mp_type_bytes NATMOD_BUILTIN_TYPE(MP_QSTR_bytes)
#define mp_type_bytearray NATMOD_BUILTIN_TYPE(MP_QSTR_bytearray)
#define mp_type_EOFError NATMOD_BUILTIN_TYPE(MP_QSTR_EOFError)
#define mp_type_IndexError NATMOD_BUILTIN_TYPE(MP_QSTR_IndexError)
#define mp_type_KeyError NATMOD_BUILTIN_TYPE(MP_QSTR_KeyError)
#define mp_type_NotImplementedError NATMOD_BUILTIN_TYPE(MP_QSTR_NotImplementedError)
#define mp_type_RuntimeError NATMOD_BUILTIN_TYPE(MP_QSTR_RuntimeError)
#define mp_type_TypeError NATMOD_BUILTIN_TYPE(MP_QSTR_TypeError)
#define mp_type_ValueError NATMOD_BUILTIN_TYPE(MP_QSTR_ValueError)
#define mp_type_ZeroDivisionError NATMOD_BUILTIN_TYPE(MP_QSTR_ZeroDivisionError)
#define mp_type_MemoryError NATMOD_BUILTIN_TYPE(MP_QSTR_MemoryError)
#define mp_type_ImportError NATMOD_BUILTIN_TYPE(MP_QSTR_ImportError)
#define mp_type_slice NATMOD_BUILTIN_TYPE(MP_QSTR_slice)
#define mp_type_staticmethod NATMOD_BUILTIN_TYPE(MP_QSTR_staticmethod)
#define mp_type_float NATMOD_BUILTIN_TYPE(MP_QSTR_float)

// Let the binding keep its leading static while the generator owns the storage.
#undef MP_DEFINE_CONST_STATICMETHOD_OBJ
#define MP_DEFINE_CONST_STATICMETHOD_OBJ(obj_name, fun_name) \
    int natmod_unused_##obj_name __attribute__((unused)); \
    extern mp_rom_obj_static_class_method_t obj_name
#endif

#define mp_call_function_0(fun) (mp_call_function_n_kw((fun), 0, 0, NULL))
#define mp_call_function_1(fun, arg) natmod_call_1((fun), (arg))
#define mp_call_function_2(fun, a, b) natmod_call_2((fun), (a), (b))
#define mp_call_method_n_kw(n_args, n_kw, args) (mp_fun_table.call_method_n_kw((n_args), (n_kw), (args)))
// A buffer would select the native emitter's iterator protocol.
#define mp_getiter(o, iter_buf) ((void)(iter_buf), mp_fun_table.getiter((o), NULL))
#define mp_obj_tuple_getiter(o, iter_buf) mp_getiter((o), (iter_buf))
#define mp_iternext(o) (mp_fun_table.iternext(MP_OBJ_TO_PTR(o)))
#define mp_obj_str_get_qstr natmod_obj_str_get_qstr
#define mp_map_lookup natmod_map_lookup
#define mp_map_init_fixed_table natmod_map_init_fixed_table
#define mp_obj_get_float_maybe natmod_obj_get_float_maybe
#define mp_obj_get_int_maybe natmod_obj_get_int_maybe
// The dynruntime inline binds its TypeError lookup before the aliases above.
#undef mp_obj_get_array
#define mp_obj_get_array natmod_obj_get_array
#undef mp_obj_len
#define mp_obj_len(o) natmod_call_1(natmod_load_builtin(MP_QSTR_len), (o))
#define mp_obj_float_get mp_obj_get_float
#undef mp_raise_OSError
#define mp_raise_OSError(er) nlr_raise(natmod_call_1(natmod_load_builtin(MP_QSTR_OSError), MP_OBJ_NEW_SMALL_INT(er)))
#define mp_raise_msg_varg natmod_raise_msg_varg
#define mp_obj_new_exception_msg_vlist natmod_new_exception_msg_vlist
#define mp_print_str(print, s) (mp_printf((print), "%s", (s)))
#define mp_obj_print_helper natmod_obj_print_helper
#define mp_obj_new_bytearray natmod_new_bytearray
// The memoryview uses the bytearray's 'B' typecode.
#define mp_obj_new_memoryview(typecode, n, items) natmod_new_memoryview((n), (items))
#define mp_stream_rw natmod_stream_rw
#define mp_stream_seek natmod_stream_seek
#undef mp_builtin_open_obj
#define mp_builtin_open_obj (*(const mp_obj_base_t *)MP_OBJ_TO_PTR(natmod_load_builtin(MP_QSTR_open)))
#undef mp_const_empty_map
#define mp_const_empty_map ((const mp_map_t){ .all_keys_are_qstrs = 1, .is_fixed = 1, .is_ordered = 1 })
#define mp_builtin_open natmod_open
#define mp_stream_close natmod_stream_close
#define mp_obj_slice_indices natmod_slice_indices
#define vstr_init natmod_vstr_init
#define vstr_add_str(v, s) natmod_vstr_add_strn((v), (s), strlen(s))
#define vstr_printf natmod_vstr_printf
#define vstr_clear(v) (m_del(char, (v)->buf, (v)->alloc))
#define vstr_init_len natmod_vstr_init_len
#define mp_obj_new_bytes_from_vstr(v) (mp_obj_new_bytes((const byte *)(v)->buf, (v)->len))
#define mp_identity_obj natmod_identity_obj
// The inline dynruntime allocators bind their own MemoryError lookup.
#undef m_malloc_fail
#define m_malloc_fail natmod_malloc_fail
#undef m_malloc
#define m_malloc(n) natmod_realloc_checked(NULL, (n), false)
#undef m_realloc
#define m_realloc(ptr, n) natmod_realloc_checked((ptr), (n), true)
#undef mp_obj_malloc_helper
#define mp_obj_malloc_helper natmod_obj_malloc_helper
#undef m_malloc_maybe
#define m_malloc_maybe(n) (mp_fun_table.realloc_(NULL, (n), false))
// Leaves the lookup to the interpreter, which does the same thing next.
#define mp_convert_member_lookup(self, type, member, dest) ((dest)[1] = MP_OBJ_SENTINEL)

MP_NORETURN void natmod_malloc_fail(size_t num_bytes);
void *natmod_realloc_checked(void *ptr, size_t num_bytes, bool allow_move);
void *natmod_obj_malloc_helper(size_t num_bytes, const mp_obj_type_t *type);
mp_obj_t natmod_open(size_t n_args, const mp_obj_t *args, mp_map_t *kw);
mp_obj_t natmod_stream_close(mp_obj_t stream);
#if MICROPY_PY_BUILTINS_SLICE
void natmod_slice_indices(mp_obj_t slice, mp_int_t len, mp_bound_slice_t *out);
#endif
void natmod_vstr_init(vstr_t *vstr, size_t alloc);
void natmod_vstr_add_strn(vstr_t *vstr, const char *s, size_t n);
void natmod_vstr_printf(vstr_t *vstr, const char *fmt, ...);
mp_obj_t natmod_call_1(mp_obj_t fun, mp_obj_t arg);
mp_obj_t natmod_call_2(mp_obj_t fun, mp_obj_t a, mp_obj_t b);
mp_map_elem_t *natmod_map_lookup(mp_map_t *map, mp_obj_t index, mp_map_lookup_kind_t kind);
qstr natmod_obj_str_get_qstr(mp_obj_t o);
void natmod_map_init_fixed_table(mp_map_t *map, size_t n, const mp_obj_t *table);
void natmod_obj_get_array(mp_obj_t obj, size_t *len, mp_obj_t **items);
bool natmod_obj_get_int_maybe(mp_const_obj_t arg, mp_int_t *value);
#if MICROPY_PY_BUILTINS_FLOAT
bool natmod_obj_get_float_maybe(mp_obj_t arg, mp_float_t *value);
#endif
MP_NORETURN void natmod_raise_msg_varg(const mp_obj_type_t *type, const char *fmt, ...);
mp_obj_t natmod_new_exception_msg_vlist(const mp_obj_type_t *type, const char *fmt, va_list ap);
void natmod_obj_print_helper(const mp_print_t *print, mp_obj_t o, mp_print_kind_t kind);
void natmod_vstr_init_len(vstr_t *vstr, size_t len);
mp_obj_t natmod_new_bytearray(size_t n, const void *items);
mp_obj_t natmod_new_memoryview(size_t n, void *items);
mp_uint_t natmod_stream_rw(mp_obj_t stream, void *buf, mp_uint_t size, int *errcode, byte flags);
mp_off_t natmod_stream_seek(mp_obj_t stream, mp_off_t offset, int whence, int *errcode);
extern const mp_obj_fun_builtin_fixed_t natmod_identity_obj;

// Whether `bytes` more of C stack can be used before the interpreter's limit.
bool natmod_stack_has(size_t bytes);

#endif // NATMOD_SHIMS_H
