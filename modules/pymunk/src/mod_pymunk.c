// pymunk for MicroPython and CircuitPython: 2D rigid-body physics on
// Chipmunk2D, with pymunk's Python API.
//
//   import pymunk
//   space = pymunk.Space()
//   space.gravity = (0, 900)
//   body = pymunk.Body(1, pymunk.moment_for_circle(1, 0, 10))
//   body.position = (50, 0)
//   shape = pymunk.Circle(body, 10)
//   shape.elasticity = 0.8
//   space.add(body, shape)
//   space.step(1 / 60)
//   print(body.position)
//
// A script written for desktop pymunk runs on this module; README.md lists
// what it leaves out. Chipmunk is single precision here (CP_USE_DOUBLES=0).
//
// Stock MicroPython's native module keeps the engine graph in the GC heap.
// In firmware each Python object owns the Chipmunk struct it made in the C
// heap. Python objects that share a Space can be finalised in any
// order, so a Space, and everything added to it, is torn down as one unit by
// whichever of them is finalised last (pm_token_t below): nothing is freed
// while another object still points at it, and nothing reads a Python object
// that may already be gone.
//
// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "py/builtin.h"
#include "py/nlr.h"
#include "py/obj.h"
#include "py/objlist.h"
#include "py/objstr.h"
#include "py/objtuple.h"
#include "py/runtime.h"

// Chipmunk is always single precision with debug asserts off here, even on
// CMake ports where per-file compile definitions do not cross directory scope.
#ifndef NDEBUG
#define NDEBUG 1
#endif
#ifndef CP_USE_DOUBLES
#define CP_USE_DOUBLES 0
#endif

// Chipmunk's headers compare floats and mix precisions in inline functions.
// They are not ours, so the warnings the rest of this file is built under stop
// at the include.
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wfloat-equal"
#pragma GCC diagnostic ignored "-Wdouble-promotion"
#pragma GCC diagnostic ignored "-Wfloat-conversion"
#pragma GCC diagnostic ignored "-Wunused-parameter"
#pragma GCC diagnostic ignored "-Wsign-compare"
#include "pymunk_alloc.h"
#include "chipmunk/chipmunk.h"
#include "chipmunk/chipmunk_unsafe.h"
#include "chipmunk/chipmunk_private.h"
#pragma GCC diagnostic pop

#ifndef PYMUNK_REVISION
#define PYMUNK_REVISION "unknown"
#endif

#define F(x) ((cpFloat)(x))
#define PF(x) mp_obj_new_float((mp_float_t)(x))

// --- Errors raised from inside Chipmunk ---------------------------------------

// chipmunk.c calls this where upstream prints and aborts (see ORIGIN.txt).
void pymunk_chipmunk_error(const char *text, int is_error);
void pymunk_chipmunk_error(const char *text, int is_error) {
    if (is_error) {
        mp_raise_msg_varg(&mp_type_RuntimeError, MP_ERROR_TEXT("Chipmunk: %s"), text);
    }
}

void pymunk_allocation_failed(void) {
    m_malloc_fail(0);
}

// For work Chipmunk can do without: true if it finished.
cpBool pymunk_try(void (*work)(void *), void *data) {
    nlr_buf_t nlr;
    if (nlr_push(&nlr) == 0) {
        work(data);
        nlr_pop();
        return cpTrue;
    }
    return cpFalse;
}

#ifdef PYMUNK_FAULT_INJECT
// Fails the Nth allocation from now; zero disables.
#if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
mp_uint_t pm_allocations_left;
#else
static mp_uint_t pm_allocations_left;
static size_t pm_native_allocations;

void pymunk_free(void *ptr) {
    if (ptr != NULL) {
        pm_native_allocations--;
    }
    free(ptr);
}

static mp_obj_t fault_native_allocations(void) {
    return mp_obj_new_int_from_uint(pm_native_allocations);
}
static MP_DEFINE_CONST_FUN_OBJ_0(fault_native_allocations_obj, fault_native_allocations);
#endif

static void allocation_checkpoint(void) {
    if (pm_allocations_left != 0 && --pm_allocations_left == 0) {
        pymunk_allocation_failed();
    }
}

static mp_obj_t fault_after(mp_obj_t count) {
    mp_int_t remaining = (mp_int_t)pm_allocations_left - 1;
    pm_allocations_left = (mp_uint_t)mp_obj_get_int(count) + 1;
    return MP_OBJ_NEW_SMALL_INT(remaining);
}
static MP_DEFINE_CONST_FUN_OBJ_1(fault_after_obj, fault_after);
#define PM_ALLOC_CHECK() allocation_checkpoint()
#else
#define PM_ALLOC_CHECK() ((void)0)
#endif

void *pymunk_calloc(size_t count, size_t size) {
    PM_ALLOC_CHECK();
    #if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
    if (size && count > SIZE_MAX / size) {
        pymunk_allocation_failed();
    }
    size_t bytes = count * size;
    return bytes ? memset(m_malloc(bytes), 0, bytes) : NULL;
    #else
    void *ptr = calloc(count, size);
    if (ptr == NULL && count != 0 && size != 0) {
        pymunk_allocation_failed();
    }
    #ifdef PYMUNK_FAULT_INJECT
    pm_native_allocations += ptr != NULL;
    #endif
    return ptr;
    #endif
}

void *pymunk_realloc(void *ptr, size_t size) {
    PM_ALLOC_CHECK();
    #if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
    return m_realloc(ptr, size);
    #else
    #ifdef PYMUNK_FAULT_INJECT
    bool new_block = ptr == NULL;
    #endif
    void *result = realloc(ptr, size);
    if (result == NULL && size != 0) {
        pymunk_allocation_failed();
    }
    #ifdef PYMUNK_FAULT_INJECT
    pm_native_allocations += new_block && result != NULL;
    #endif
    return result;
    #endif
}

// --- Object layouts -----------------------------------------------------------

typedef struct {
    mp_obj_base_t base;
    cpFloat x, y;
} pm_vec_t;

typedef struct {
    mp_obj_base_t base;
    cpGroup group;
    cpBitmask categories, mask;
} pm_filter_t;

// What a Space owns, in the C heap. live counts the Space object and every
// object added to it that has not been finalised yet; the one that brings it
// to 0 frees all of them.
typedef struct {
    void *p;
    uint8_t kind;
} pm_ent_t;

enum { K_BODY, K_SHAPE, K_CONSTRAINT };

typedef struct {
    cpSpace *sp;
    int live;
    size_t n, cap;
    pm_ent_t *ents;
} pm_token_t;

typedef struct {
    mp_obj_base_t base;
    cpBody *b;
    bool owned;             // false for a Space's static body
    pm_token_t *tok;        // set while it is in a Space
    mp_obj_t space;
} pm_body_t;

typedef struct {
    mp_obj_base_t base;
    cpShape *s;
    pm_token_t *tok;
    mp_obj_t space;
    mp_obj_t body;
} pm_shape_t;

typedef struct {
    mp_obj_base_t base;
    cpConstraint *c;
    pm_token_t *tok;
    mp_obj_t space;
    mp_obj_t a, b;
} pm_cons_t;

typedef struct pm_arb pm_arb_t;

typedef struct {
    mp_obj_base_t base;
    cpSpace *sp;
    pm_token_t *tok;
    mp_obj_t bodies, shapes, constraints;   // lists of the objects added
    mp_obj_t handlers;                      // lists the collision callbacks read
    mp_obj_t static_body;
    mp_obj_t exc;                           // raised by a callback, rethrown after step()
    pm_arb_t *spare_arbiters;
    size_t spare_arbiter_count;
} pm_space_t;

struct pm_arb {
    mp_obj_base_t base;
    cpArbiter *arb;
    bool process;
    pm_arb_t *next;
};

typedef struct {
    mp_obj_base_t base;
    mp_obj_t slots;         // [begin, pre_solve, post_solve, separate, data]
} pm_handler_t;

typedef struct {
    mp_obj_base_t base;
    mp_obj_t shape, point, a, b;    // distance and gradient, or normal and alpha
} pm_info_t;

#if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
#define PM_ARG_TABLE const
// Both the binding and the engine use the GC heap in the native build.
#define PM_OBJ_ALLOC(struct_type, type) mp_obj_malloc(struct_type, type)
#define PM_TYPE(name) extern mp_obj_full_type_t name
#define PM_TYPE_REF(name) ((mp_obj_type_t *)&(name))
#else
#define PM_ARG_TABLE static const
#define PM_OBJ_ALLOC(struct_type, type) mp_obj_malloc_with_finaliser(struct_type, type)
#define PM_TYPE(name) extern const mp_obj_type_t name
#define PM_TYPE_REF(name) (&(name))
#endif

PM_TYPE(pm_vec_type);
PM_TYPE(pm_filter_type);
PM_TYPE(pm_body_type);
PM_TYPE(pm_shape_type);
PM_TYPE(pm_circle_type);
PM_TYPE(pm_segment_type);
PM_TYPE(pm_poly_type);
PM_TYPE(pm_cons_type);
PM_TYPE(pm_pin_type);
PM_TYPE(pm_slide_type);
PM_TYPE(pm_pivot_type);
PM_TYPE(pm_spring_type);
PM_TYPE(pm_motor_type);
PM_TYPE(pm_space_type);
PM_TYPE(pm_arb_type);
PM_TYPE(pm_handler_type);
PM_TYPE(pm_pointinfo_type);
PM_TYPE(pm_seginfo_type);

// --- Conversions --------------------------------------------------------------

#if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
// The stock dynruntime cast only checks the immediate parent. Follow Python
// bases until the layout of the instance's one native member is known.
static bool has_native_base(const mp_obj_type_t *type, const mp_obj_type_t *base) {
    while (type->flags & MP_TYPE_FLAG_INSTANCE_TYPE) {
        const mp_obj_base_t *parent = MP_OBJ_TYPE_GET_SLOT_OR_NULL(type, parent);
        if (parent == NULL) {
            return false;
        }
        if (parent->type == &mp_type_tuple) {
            const mp_obj_tuple_t *bases = (const mp_obj_tuple_t *)parent;
            for (size_t i = 0; i < bases->len; i++) {
                if (has_native_base(MP_OBJ_TO_PTR(bases->items[i]), base)) {
                    return true;
                }
            }
            return false;
        }
        type = (const mp_obj_type_t *)parent;
    }
    return type == base;
}
#endif

static void *native(mp_obj_t o, const mp_obj_type_t *t) {
    #if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
    const mp_obj_type_t *type = mp_obj_get_type(o);
    if (type == t) {
        return MP_OBJ_TO_PTR(o);
    }
    if (!has_native_base(type, t)) {
        return NULL;
    }
    mp_obj_t r = ((mp_obj_instance_t *)MP_OBJ_TO_PTR(o))->subobj[0];
    return mp_obj_is_type(r, t) ? MP_OBJ_TO_PTR(r) : NULL;
    #else
    mp_obj_t r = mp_obj_cast_to_native_base(o, MP_OBJ_FROM_PTR(t));
    return r == MP_OBJ_NULL ? NULL : MP_OBJ_TO_PTR(r);
    #endif
}

static void *need(mp_obj_t o, const mp_obj_type_t *t, qstr what) {
    void *p = native(o, t);
    if (p == NULL) {
        mp_raise_msg_varg(&mp_type_TypeError, MP_ERROR_TEXT("expected %q"), what);
    }
    return p;
}

static pm_shape_t *as_shape(mp_obj_t o) {
    const mp_obj_type_t *t = mp_obj_get_type(o);
    return (t == PM_TYPE_REF(pm_circle_type) || t == PM_TYPE_REF(pm_segment_type) || t == PM_TYPE_REF(pm_poly_type)) ? MP_OBJ_TO_PTR(o) : NULL;
}

static pm_cons_t *as_cons(mp_obj_t o) {
    const mp_obj_type_t *t = mp_obj_get_type(o);
    return (t == PM_TYPE_REF(pm_pin_type) || t == PM_TYPE_REF(pm_slide_type) || t == PM_TYPE_REF(pm_pivot_type) || t == PM_TYPE_REF(pm_spring_type) ||
        t == PM_TYPE_REF(pm_motor_type)) ? MP_OBJ_TO_PTR(o) : NULL;
}

static mp_obj_t new_vec(cpVect v) {
    pm_vec_t *o = mp_obj_malloc(pm_vec_t, PM_TYPE_REF(pm_vec_type));
    o->x = v.x;
    o->y = v.y;
    return MP_OBJ_FROM_PTR(o);
}

static cpVect get_vec(mp_obj_t o) {
    pm_vec_t *v = native(o, PM_TYPE_REF(pm_vec_type));
    if (v != NULL) {
        return cpv(v->x, v->y);
    }
    size_t n;
    mp_obj_t *items;
    mp_obj_get_array(o, &n, &items);
    if (n != 2) {
        mp_raise_ValueError(MP_ERROR_TEXT("a vector has 2 numbers"));
    }
    return cpv(F(mp_obj_get_float(items[0])), F(mp_obj_get_float(items[1])));
}

static cpFloat get_f(mp_obj_t o) {
    return F(mp_obj_get_float(o));
}

static bool is_number(mp_obj_t o) {
    return mp_obj_is_int(o) || mp_obj_is_float(o);
}

static mp_obj_t new_filter(cpShapeFilter f) {
    pm_filter_t *o = mp_obj_malloc(pm_filter_t, PM_TYPE_REF(pm_filter_type));
    o->group = f.group;
    o->categories = f.categories;
    o->mask = f.mask;
    return MP_OBJ_FROM_PTR(o);
}

static cpShapeFilter get_filter(mp_obj_t o) {
    if (o == mp_const_none || o == MP_OBJ_NULL) {
        return CP_SHAPE_FILTER_ALL;
    }
    pm_filter_t *f = need(o, PM_TYPE_REF(pm_filter_type), MP_QSTR_ShapeFilter);
    return cpShapeFilterNew(f->group, f->categories, f->mask);
}

static mp_obj_t new_uint(cpBitmask v) {
    return mp_obj_new_int_from_uint((mp_uint_t)v);
}

static mp_obj_t from_userdata(void *p) {
    return p == NULL ? mp_const_none : MP_OBJ_FROM_PTR(p);
}

static mp_obj_t vec_tuple2(mp_obj_t a, mp_obj_t b) {
    mp_obj_t items[2] = {a, b};
    return mp_obj_new_tuple(2, items);
}

// Keyword and positional arguments in one go: allowed[] lists them in order.
static void parse_args(size_t n_args, const mp_obj_t *args, size_t n_kw, size_t n_allowed, const mp_arg_t *allowed,
    mp_arg_val_t *vals) {
    mp_map_t kw_args;
    mp_map_init_fixed_table(&kw_args, n_kw, args + n_args);
    mp_arg_parse_all(n_args, args, &kw_args, n_allowed, allowed, vals);
}

// --- Vec2d --------------------------------------------------------------------

static mp_obj_t vec_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_x, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_y, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[2];
    parse_args(n_args, all_args, n_kw, 2, allowed, a);
    cpVect v = cpvzero;
    if (a[1].u_obj == MP_OBJ_NULL && a[0].u_obj != MP_OBJ_NULL && !is_number(a[0].u_obj)) {
        v = get_vec(a[0].u_obj);            // Vec2d((x, y))
    } else {
        if (a[0].u_obj != MP_OBJ_NULL) {
            v.x = get_f(a[0].u_obj);
        }
        if (a[1].u_obj != MP_OBJ_NULL) {
            v.y = get_f(a[1].u_obj);
        }
    }
    pm_vec_t *o = mp_obj_malloc(pm_vec_t, type);
    o->x = v.x;
    o->y = v.y;
    return MP_OBJ_FROM_PTR(o);
}

static void vec_print(const mp_print_t *print, mp_obj_t self_in, mp_print_kind_t kind) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    mp_print_str(print, "Vec2d(");
    mp_obj_print_helper(print, PF(v->x), PRINT_REPR);
    mp_print_str(print, ", ");
    mp_obj_print_helper(print, PF(v->y), PRINT_REPR);
    mp_print_str(print, ")");
}

static mp_obj_t vec_unary_op(mp_unary_op_t op, mp_obj_t self_in) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    switch (op) {
        case MP_UNARY_OP_LEN:
            return MP_OBJ_NEW_SMALL_INT(2);
        case MP_UNARY_OP_NEGATIVE:
            return new_vec(cpv(-v->x, -v->y));
        case MP_UNARY_OP_POSITIVE:
            return self_in;
        case MP_UNARY_OP_ABS:
            return PF(cpvlength(cpv(v->x, v->y)));
        case MP_UNARY_OP_BOOL:
            return mp_obj_new_bool(v->x < 0 || v->x > 0 || v->y < 0 || v->y > 0);
        default:
            return MP_OBJ_NULL;
    }
}

static bool operand_vec(mp_obj_t o, cpVect *out) {
    pm_vec_t *v = native(o, PM_TYPE_REF(pm_vec_type));
    if (v != NULL) {
        *out = cpv(v->x, v->y);
        return true;
    }
    if (mp_obj_is_type(o, &mp_type_tuple) || mp_obj_is_type(o, &mp_type_list)) {
        size_t n;
        mp_obj_t *items;
        mp_obj_get_array(o, &n, &items);
        if (n == 2 && is_number(items[0]) && is_number(items[1])) {
            *out = cpv(get_f(items[0]), get_f(items[1]));
            return true;
        }
    }
    return false;
}

static mp_obj_t vec_binary_op(mp_binary_op_t op, mp_obj_t lhs, mp_obj_t rhs) {
    pm_vec_t *l = MP_OBJ_TO_PTR(lhs);
    cpVect a = cpv(l->x, l->y), b;
    bool rhs_vec = operand_vec(rhs, &b);
    switch (op) {
        case MP_BINARY_OP_ADD:
            return rhs_vec ? new_vec(cpvadd(a, b)) : MP_OBJ_NULL;
        case MP_BINARY_OP_SUBTRACT:
            return rhs_vec ? new_vec(cpvsub(a, b)) : MP_OBJ_NULL;
        case MP_BINARY_OP_MULTIPLY:
            if (rhs_vec) {
                return new_vec(cpv(a.x * b.x, a.y * b.y));
            }
            return is_number(rhs) ? new_vec(cpvmult(a, get_f(rhs))) : MP_OBJ_NULL;
        case MP_BINARY_OP_TRUE_DIVIDE:
            if (rhs_vec) {
                if (!(b.x < 0 || b.x > 0) || !(b.y < 0 || b.y > 0)) {
                    mp_raise_msg(&mp_type_ZeroDivisionError, MP_ERROR_TEXT("division by zero"));
                }
                return new_vec(cpv(a.x / b.x, a.y / b.y));
            }
            if (is_number(rhs)) {
                cpFloat d = get_f(rhs);
                if (!(d < 0 || d > 0)) {
                    mp_raise_msg(&mp_type_ZeroDivisionError, MP_ERROR_TEXT("division by zero"));
                }
                return new_vec(cpv(a.x / d, a.y / d));
            }
            return MP_OBJ_NULL;
        case MP_BINARY_OP_EQUAL:
            return mp_obj_new_bool(rhs_vec && !(a.x < b.x || a.x > b.x || a.y < b.y || a.y > b.y));
        case MP_BINARY_OP_NOT_EQUAL:
            return mp_obj_new_bool(!(rhs_vec && !(a.x < b.x || a.x > b.x || a.y < b.y || a.y > b.y)));
        default:
            return MP_OBJ_NULL;
    }
}

static mp_obj_t vec_subscr(mp_obj_t self_in, mp_obj_t index, mp_obj_t value) {
    if (value != MP_OBJ_SENTINEL) {
        return MP_OBJ_NULL;                 // a Vec2d can't be changed
    }
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    mp_int_t i = mp_obj_get_int(index);
    if (i < 0) {
        i += 2;
    }
    if (i < 0 || i > 1) {
        mp_raise_msg(&mp_type_IndexError, MP_ERROR_TEXT("Vec2d index out of range"));
    }
    return PF(i == 0 ? v->x : v->y);
}

static mp_obj_t vec_getiter(mp_obj_t self_in, mp_obj_iter_buf_t *iter_buf) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    mp_obj_t items[2] = {PF(v->x), PF(v->y)};
    return mp_getiter(mp_obj_new_tuple(2, items), iter_buf);
}

static void vec_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    if (dest[0] != MP_OBJ_NULL) {
        return;
    }
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    if (attr == MP_QSTR_x) {
        dest[0] = PF(v->x);
    } else if (attr == MP_QSTR_y) {
        dest[0] = PF(v->y);
    } else if (attr == MP_QSTR_length) {
        dest[0] = PF(cpvlength(cpv(v->x, v->y)));
    } else if (attr == MP_QSTR_length_squared) {
        dest[0] = PF(cpvlengthsq(cpv(v->x, v->y)));
    } else if (attr == MP_QSTR_angle) {
        dest[0] = PF(cpvtoangle(cpv(v->x, v->y)));
    } else if (attr == MP_QSTR_angle_degrees) {
        dest[0] = PF(cpvtoangle(cpv(v->x, v->y)) * F(180.0 / 3.14159265358979323846));
    } else {
        dest[1] = MP_OBJ_SENTINEL;
    }
}

static mp_obj_t vec_normalized(mp_obj_t self_in) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    return new_vec(cpvnormalize(cpv(v->x, v->y)));
}
static MP_DEFINE_CONST_FUN_OBJ_1(vec_normalized_obj, vec_normalized);

static mp_obj_t vec_perpendicular(mp_obj_t self_in) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    return new_vec(cpvperp(cpv(v->x, v->y)));
}
static MP_DEFINE_CONST_FUN_OBJ_1(vec_perpendicular_obj, vec_perpendicular);

static mp_obj_t vec_dot(mp_obj_t self_in, mp_obj_t other) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    return PF(cpvdot(cpv(v->x, v->y), get_vec(other)));
}
static MP_DEFINE_CONST_FUN_OBJ_2(vec_dot_obj, vec_dot);

static mp_obj_t vec_cross(mp_obj_t self_in, mp_obj_t other) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    return PF(cpvcross(cpv(v->x, v->y), get_vec(other)));
}
static MP_DEFINE_CONST_FUN_OBJ_2(vec_cross_obj, vec_cross);

static mp_obj_t vec_rotated(mp_obj_t self_in, mp_obj_t angle) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    return new_vec(cpvrotate(cpv(v->x, v->y), cpvforangle(get_f(angle))));
}
static MP_DEFINE_CONST_FUN_OBJ_2(vec_rotated_obj, vec_rotated);

static mp_obj_t vec_rotated_degrees(mp_obj_t self_in, mp_obj_t angle) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    return new_vec(cpvrotate(cpv(v->x, v->y), cpvforangle(get_f(angle) * F(3.14159265358979323846 / 180.0))));
}
static MP_DEFINE_CONST_FUN_OBJ_2(vec_rotated_degrees_obj, vec_rotated_degrees);

static mp_obj_t vec_get_distance(mp_obj_t self_in, mp_obj_t other) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    return PF(cpvdist(cpv(v->x, v->y), get_vec(other)));
}
static MP_DEFINE_CONST_FUN_OBJ_2(vec_get_distance_obj, vec_get_distance);

static mp_obj_t vec_get_dist_sqrd(mp_obj_t self_in, mp_obj_t other) {
    pm_vec_t *v = MP_OBJ_TO_PTR(self_in);
    return PF(cpvdistsq(cpv(v->x, v->y), get_vec(other)));
}
static MP_DEFINE_CONST_FUN_OBJ_2(vec_get_dist_sqrd_obj, vec_get_dist_sqrd);

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t vec_locals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_normalized), MP_ROM_PTR(&vec_normalized_obj)},
    {MP_ROM_QSTR(MP_QSTR_perpendicular), MP_ROM_PTR(&vec_perpendicular_obj)},
    {MP_ROM_QSTR(MP_QSTR_dot), MP_ROM_PTR(&vec_dot_obj)},
    {MP_ROM_QSTR(MP_QSTR_cross), MP_ROM_PTR(&vec_cross_obj)},
    {MP_ROM_QSTR(MP_QSTR_rotated), MP_ROM_PTR(&vec_rotated_obj)},
    {MP_ROM_QSTR(MP_QSTR_rotated_degrees), MP_ROM_PTR(&vec_rotated_degrees_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_distance), MP_ROM_PTR(&vec_get_distance_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_dist_sqrd), MP_ROM_PTR(&vec_get_dist_sqrd_obj)},
};
static MP_DEFINE_CONST_DICT(vec_locals, vec_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_vec_type, MP_QSTR_Vec2d, MP_TYPE_FLAG_NONE,
    make_new, vec_make_new,
    print, vec_print,
    unary_op, vec_unary_op,
    binary_op, vec_binary_op,
    subscr, vec_subscr,
    iter, vec_getiter,
    attr, vec_attr,
    locals_dict, &vec_locals);
#endif

// --- ShapeFilter --------------------------------------------------------------

static mp_obj_t filter_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_group, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_categories, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_mask, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[3];
    parse_args(n_args, all_args, n_kw, 3, allowed, a);
    pm_filter_t *o = mp_obj_malloc(pm_filter_t, type);
    o->group = a[0].u_obj == MP_OBJ_NULL ? CP_NO_GROUP : (cpGroup)mp_obj_get_int_truncated(a[0].u_obj);
    o->categories = a[1].u_obj == MP_OBJ_NULL ? CP_ALL_CATEGORIES : (cpBitmask)mp_obj_get_int_truncated(a[1].u_obj);
    o->mask = a[2].u_obj == MP_OBJ_NULL ? CP_ALL_CATEGORIES : (cpBitmask)mp_obj_get_int_truncated(a[2].u_obj);
    return MP_OBJ_FROM_PTR(o);
}

static void filter_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    if (dest[0] != MP_OBJ_NULL) {
        return;
    }
    pm_filter_t *f = MP_OBJ_TO_PTR(self_in);
    if (attr == MP_QSTR_group) {
        dest[0] = mp_obj_new_int_from_uint((mp_uint_t)f->group);
    } else if (attr == MP_QSTR_categories) {
        dest[0] = new_uint(f->categories);
    } else if (attr == MP_QSTR_mask) {
        dest[0] = new_uint(f->mask);
    } else {
        dest[1] = MP_OBJ_SENTINEL;
    }
}

static mp_obj_t filter_rejects_collision(mp_obj_t self_in, mp_obj_t other) {
    pm_filter_t *f = MP_OBJ_TO_PTR(self_in);
    pm_filter_t *g = need(other, PM_TYPE_REF(pm_filter_type), MP_QSTR_ShapeFilter);
    bool same_group = f->group != CP_NO_GROUP && f->group == g->group;
    bool pass = (f->categories & g->mask) != 0 && (g->categories & f->mask) != 0;
    return mp_obj_new_bool(same_group || !pass);
}
static MP_DEFINE_CONST_FUN_OBJ_2(filter_rejects_collision_obj, filter_rejects_collision);

static mp_obj_t filter_binary_op(mp_binary_op_t op, mp_obj_t lhs, mp_obj_t rhs) {
    if (op != MP_BINARY_OP_EQUAL && op != MP_BINARY_OP_NOT_EQUAL) {
        return MP_OBJ_NULL;
    }
    pm_filter_t *f = MP_OBJ_TO_PTR(lhs), *g = native(rhs, PM_TYPE_REF(pm_filter_type));
    bool eq = g != NULL && f->group == g->group && f->categories == g->categories && f->mask == g->mask;
    return mp_obj_new_bool(op == MP_BINARY_OP_EQUAL ? eq : !eq);
}

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t filter_locals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_rejects_collision), MP_ROM_PTR(&filter_rejects_collision_obj)},
};
static MP_DEFINE_CONST_DICT(filter_locals, filter_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_filter_type, MP_QSTR_ShapeFilter, MP_TYPE_FLAG_NONE,
    make_new, filter_make_new,
    binary_op, filter_binary_op,
    attr, filter_attr,
    locals_dict, &filter_locals);
#endif

// --- Teardown -----------------------------------------------------------------

static void tok_reserve(pm_token_t *t) {
    if (t->n == t->cap) {
        size_t cap = t->cap ? t->cap * 2 : 16;
        pm_ent_t *e = cprealloc(t->ents, cap * sizeof(pm_ent_t));
        memset(e + t->cap, 0, (cap - t->cap) * sizeof(*e));
        t->ents = e;
        t->cap = cap;
    }
}

static void tok_add(pm_token_t *t, void *p, uint8_t kind) {
    t->ents[t->n].p = p;
    t->ents[t->n].kind = kind;
    t->n++;
}

static void tok_del(pm_token_t *t, void *p) {
    for (size_t i = 0; i < t->n; i++) {
        if (t->ents[i].p == p) {
            t->ents[i] = t->ents[--t->n];
            t->ents[t->n].p = NULL;
            return;
        }
    }
}

// The last object of a Space to be finalised frees them all. cpSpaceFree reads
// the bodies, so they go after it; no callback runs, no Python object is read.
static void tok_release(pm_token_t *t) {
    if (--t->live > 0) {
        return;
    }
    cpSpaceFree(t->sp);
    for (size_t i = 0; i < t->n; i++) {
        switch (t->ents[i].kind) {
            case K_BODY:
                cpBodyFree(t->ents[i].p);
                break;
            case K_SHAPE:
                cpShapeFree(t->ents[i].p);
                break;
            default:
                cpConstraintFree(t->ents[i].p);
                break;
        }
    }
    cpfree(t->ents);
    cpfree(t);
}

// --- Body ---------------------------------------------------------------------

static pm_body_t *body_alloc(const mp_obj_type_t *type) {
    pm_body_t *o = PM_OBJ_ALLOC(pm_body_t, type);
    o->b = NULL;
    o->owned = true;
    o->tok = NULL;
    o->space = mp_const_none;
    return o;
}

static mp_obj_t body_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_mass, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_moment, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_body_type, MP_ARG_INT, {.u_int = CP_BODY_TYPE_DYNAMIC}},
    };
    mp_arg_val_t a[3];
    parse_args(n_args, all_args, n_kw, 3, allowed, a);
    cpFloat mass = a[0].u_obj == MP_OBJ_NULL ? 0 : get_f(a[0].u_obj);
    cpFloat moment = a[1].u_obj == MP_OBJ_NULL ? 0 : get_f(a[1].u_obj);
    if (a[2].u_int < CP_BODY_TYPE_DYNAMIC || a[2].u_int > CP_BODY_TYPE_STATIC) {
        mp_raise_ValueError(MP_ERROR_TEXT("body_type is Body.DYNAMIC, KINEMATIC or STATIC"));
    }
    pm_body_t *o = body_alloc(type);
    if (a[2].u_int == CP_BODY_TYPE_DYNAMIC) {
        o->b = cpBodyNew(mass, moment);
    } else {
        o->b = cpBodyNew(0, 0);
        cpBodySetType(o->b, (cpBodyType)a[2].u_int);
    }
    cpBodySetUserData(o->b, o);
    return MP_OBJ_FROM_PTR(o);
}

static mp_obj_t body_del(mp_obj_t self_in) {
    pm_body_t *o = MP_OBJ_TO_PTR(self_in);
    if (o->tok != NULL) {
        pm_token_t *t = o->tok;
        o->tok = NULL;
        tok_release(t);
    } else if (o->owned && o->b != NULL) {
        cpBodyFree(o->b);
    }
    o->b = NULL;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(body_del_obj, body_del);

static cpBody *body_of(mp_obj_t o) {
    pm_body_t *b = MP_OBJ_TO_PTR(o);
    if (b->b == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("the Body was deleted"));
    }
    return b->b;
}

static void body_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    pm_body_t *o = MP_OBJ_TO_PTR(self_in);
    cpBody *b = body_of(self_in);
    bool load = dest[0] == MP_OBJ_NULL;
    mp_obj_t v = dest[1];
    #define BP_VEC(name, get, set) \
    if (attr == name) { \
        if (load) { dest[0] = new_vec(get(b)); } else { set(b, get_vec(v)); dest[0] = MP_OBJ_NULL; } \
        return; }
    #define BP_F(name, get, set) \
    if (attr == name) { \
        if (load) { dest[0] = PF(get(b)); } else { set(b, get_f(v)); dest[0] = MP_OBJ_NULL; } \
        return; }
    BP_VEC(MP_QSTR_position, cpBodyGetPosition, cpBodySetPosition)
    BP_VEC(MP_QSTR_velocity, cpBodyGetVelocity, cpBodySetVelocity)
    BP_VEC(MP_QSTR_force, cpBodyGetForce, cpBodySetForce)
    BP_VEC(MP_QSTR_center_of_gravity, cpBodyGetCenterOfGravity, cpBodySetCenterOfGravity)
    BP_F(MP_QSTR_angle, cpBodyGetAngle, cpBodySetAngle)
    BP_F(MP_QSTR_angular_velocity, cpBodyGetAngularVelocity, cpBodySetAngularVelocity)
    BP_F(MP_QSTR_torque, cpBodyGetTorque, cpBodySetTorque)
    BP_F(MP_QSTR_mass, cpBodyGetMass, cpBodySetMass)
    BP_F(MP_QSTR_moment, cpBodyGetMoment, cpBodySetMoment)
    if (attr == MP_QSTR_body_type) {
        if (load) {
            dest[0] = MP_OBJ_NEW_SMALL_INT(cpBodyGetType(b));
        } else {
            mp_int_t t = mp_obj_get_int(v);
            if (t < CP_BODY_TYPE_DYNAMIC || t > CP_BODY_TYPE_STATIC) {
                mp_raise_ValueError(MP_ERROR_TEXT("body_type is Body.DYNAMIC, KINEMATIC or STATIC"));
            }
            cpBodySetType(b, (cpBodyType)t);
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (!load) {
        return;
    }
    if (attr == MP_QSTR_is_sleeping) {
        dest[0] = mp_obj_new_bool(cpBodyIsSleeping(b));
    } else if (attr == MP_QSTR_rotation_vector) {
        dest[0] = new_vec(cpBodyGetRotation(b));
    } else if (attr == MP_QSTR_kinetic_energy) {
        dest[0] = PF(cpBodyKineticEnergy(b));
    } else if (attr == MP_QSTR_space) {
        dest[0] = o->space;
    } else {
        dest[1] = MP_OBJ_SENTINEL;
    }
    #undef BP_VEC
    #undef BP_F
}

static mp_obj_t body_apply(size_t n_args, const mp_obj_t *pos, mp_map_t *kw, int what) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_self, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_force, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_point, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[3];
    mp_arg_parse_all(n_args, pos, kw, 3, allowed, a);
    cpBody *b = body_of(a[0].u_obj);
    cpVect f = get_vec(a[1].u_obj);
    cpVect p = a[2].u_obj == MP_OBJ_NULL ? cpvzero : get_vec(a[2].u_obj);
    switch (what) {
        case 0:
            cpBodyApplyForceAtLocalPoint(b, f, p);
            break;
        case 1:
            cpBodyApplyForceAtWorldPoint(b, f, p);
            break;
        case 2:
            cpBodyApplyImpulseAtLocalPoint(b, f, p);
            break;
        default:
            cpBodyApplyImpulseAtWorldPoint(b, f, p);
            break;
    }
    return mp_const_none;
}
static mp_obj_t body_force_local(size_t n, const mp_obj_t *p, mp_map_t *k) {
    return body_apply(n, p, k, 0);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(body_force_local_obj, 2, body_force_local);
static mp_obj_t body_force_world(size_t n, const mp_obj_t *p, mp_map_t *k) {
    return body_apply(n, p, k, 1);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(body_force_world_obj, 2, body_force_world);
static mp_obj_t body_impulse_local(size_t n, const mp_obj_t *p, mp_map_t *k) {
    return body_apply(n, p, k, 2);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(body_impulse_local_obj, 2, body_impulse_local);
static mp_obj_t body_impulse_world(size_t n, const mp_obj_t *p, mp_map_t *k) {
    return body_apply(n, p, k, 3);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(body_impulse_world_obj, 2, body_impulse_world);

static mp_obj_t body_local_to_world(mp_obj_t self_in, mp_obj_t v) {
    return new_vec(cpBodyLocalToWorld(body_of(self_in), get_vec(v)));
}
static MP_DEFINE_CONST_FUN_OBJ_2(body_local_to_world_obj, body_local_to_world);

static mp_obj_t body_world_to_local(mp_obj_t self_in, mp_obj_t v) {
    return new_vec(cpBodyWorldToLocal(body_of(self_in), get_vec(v)));
}
static MP_DEFINE_CONST_FUN_OBJ_2(body_world_to_local_obj, body_world_to_local);

static mp_obj_t body_velocity_at_world_point(mp_obj_t self_in, mp_obj_t v) {
    return new_vec(cpBodyGetVelocityAtWorldPoint(body_of(self_in), get_vec(v)));
}
static MP_DEFINE_CONST_FUN_OBJ_2(body_velocity_at_world_point_obj, body_velocity_at_world_point);

static mp_obj_t body_velocity_at_local_point(mp_obj_t self_in, mp_obj_t v) {
    return new_vec(cpBodyGetVelocityAtLocalPoint(body_of(self_in), get_vec(v)));
}
static MP_DEFINE_CONST_FUN_OBJ_2(body_velocity_at_local_point_obj, body_velocity_at_local_point);

static mp_obj_t body_sleep(mp_obj_t self_in) {
    pm_body_t *o = MP_OBJ_TO_PTR(self_in);
    if (o->tok == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("a body sleeps only in a Space"));
    }
    cpBodySleep(body_of(self_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(body_sleep_obj, body_sleep);

static mp_obj_t body_activate(mp_obj_t self_in) {
    cpBodyActivate(body_of(self_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(body_activate_obj, body_activate);

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t body_locals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_DYNAMIC), MP_ROM_INT(CP_BODY_TYPE_DYNAMIC)},
    {MP_ROM_QSTR(MP_QSTR_KINEMATIC), MP_ROM_INT(CP_BODY_TYPE_KINEMATIC)},
    {MP_ROM_QSTR(MP_QSTR_STATIC), MP_ROM_INT(CP_BODY_TYPE_STATIC)},
    {MP_ROM_QSTR(MP_QSTR_apply_force_at_local_point), MP_ROM_PTR(&body_force_local_obj)},
    {MP_ROM_QSTR(MP_QSTR_apply_force_at_world_point), MP_ROM_PTR(&body_force_world_obj)},
    {MP_ROM_QSTR(MP_QSTR_apply_impulse_at_local_point), MP_ROM_PTR(&body_impulse_local_obj)},
    {MP_ROM_QSTR(MP_QSTR_apply_impulse_at_world_point), MP_ROM_PTR(&body_impulse_world_obj)},
    {MP_ROM_QSTR(MP_QSTR_local_to_world), MP_ROM_PTR(&body_local_to_world_obj)},
    {MP_ROM_QSTR(MP_QSTR_world_to_local), MP_ROM_PTR(&body_world_to_local_obj)},
    {MP_ROM_QSTR(MP_QSTR_velocity_at_world_point), MP_ROM_PTR(&body_velocity_at_world_point_obj)},
    {MP_ROM_QSTR(MP_QSTR_velocity_at_local_point), MP_ROM_PTR(&body_velocity_at_local_point_obj)},
    {MP_ROM_QSTR(MP_QSTR_sleep), MP_ROM_PTR(&body_sleep_obj)},
    {MP_ROM_QSTR(MP_QSTR_activate), MP_ROM_PTR(&body_activate_obj)},
    {MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&body_del_obj)},
};
static MP_DEFINE_CONST_DICT(body_locals, body_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_body_type, MP_QSTR_Body, MP_TYPE_FLAG_NONE,
    make_new, body_make_new,
    attr, body_attr,
    locals_dict, &body_locals);
#endif

// --- Shapes -------------------------------------------------------------------

static mp_obj_t shape_finish(const mp_obj_type_t *type, cpShape *s, mp_obj_t body) {
    pm_shape_t *o;
    PYMUNK_INIT_OR_CLEANUP((PM_ALLOC_CHECK(), o = PM_OBJ_ALLOC(pm_shape_t, type)), cpShapeFree(s));
    o->s = s;
    o->tok = NULL;
    o->space = mp_const_none;
    o->body = body;
    cpShapeSetUserData(s, o);
    return MP_OBJ_FROM_PTR(o);
}

static cpBody *body_or_null(mp_obj_t o) {
    if (o == mp_const_none) {
        return NULL;
    }
    return body_of(MP_OBJ_FROM_PTR(need(o, PM_TYPE_REF(pm_body_type), MP_QSTR_Body)));
}

static mp_obj_t circle_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_body, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_radius, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_offset, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[3];
    parse_args(n_args, all_args, n_kw, 3, allowed, a);
    cpBody *b = body_or_null(a[0].u_obj);
    cpVect off = a[2].u_obj == MP_OBJ_NULL ? cpvzero : get_vec(a[2].u_obj);
    return shape_finish(type, cpCircleShapeNew(b, get_f(a[1].u_obj), off), a[0].u_obj);
}

static mp_obj_t segment_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_body, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_a, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_b, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_radius, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[4];
    parse_args(n_args, all_args, n_kw, 4, allowed, a);
    cpBody *b = body_or_null(a[0].u_obj);
    return shape_finish(type, cpSegmentShapeNew(b, get_vec(a[1].u_obj), get_vec(a[2].u_obj), get_f(a[3].u_obj)),
        a[0].u_obj);
}

// The vertices of a Python sequence, in a GC block the caller drops.
static cpVect *get_verts(mp_obj_t seq, size_t *count) {
    size_t n;
    mp_obj_t *items;
    mp_obj_get_array(seq, &n, &items);
    if (n < 1) {
        mp_raise_ValueError(MP_ERROR_TEXT("a Poly needs vertices"));
    }
    cpVect *v = m_new(cpVect, n);
    for (size_t i = 0; i < n; i++) {
        v[i] = get_vec(items[i]);
    }
    *count = n;
    return v;
}

static cpTransform get_transform(mp_obj_t t) {
    size_t n;
    mp_obj_t *items;
    mp_obj_get_array(t, &n, &items);
    if (n != 6) {
        mp_raise_ValueError(MP_ERROR_TEXT("a transform is (a, b, c, d, tx, ty)"));
    }
    return cpTransformNew(get_f(items[0]), get_f(items[1]), get_f(items[2]), get_f(items[3]), get_f(items[4]),
        get_f(items[5]));
}

static mp_obj_t poly_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_body, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_vertices, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_transform, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_radius, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[4];
    parse_args(n_args, all_args, n_kw, 4, allowed, a);
    cpBody *b = body_or_null(a[0].u_obj);
    size_t n;
    cpVect *v = get_verts(a[1].u_obj, &n);
    cpTransform t = cpTransformIdentity;
    mp_obj_t radius = a[3].u_obj;
    if (a[2].u_obj != MP_OBJ_NULL && a[2].u_obj != mp_const_none) {
        if (is_number(a[2].u_obj) && radius == MP_OBJ_NULL) {
            radius = a[2].u_obj;            // Poly(body, vertices, radius)
        } else {
            t = get_transform(a[2].u_obj);
        }
    }
    cpShape *s = cpPolyShapeNew(b, (int)n, v, t, radius == MP_OBJ_NULL ? 0 : get_f(radius));
    m_del(cpVect, v, n);
    return shape_finish(type, s, a[0].u_obj);
}

static mp_obj_t poly_create_box(size_t n_args, const mp_obj_t *pos, mp_map_t *kw) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_body, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_size, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_radius, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[3];
    mp_arg_parse_all(n_args, pos, kw, 3, allowed, a);
    cpBody *b = body_or_null(a[0].u_obj);
    cpVect size = a[1].u_obj == MP_OBJ_NULL ? cpv(10, 10) : get_vec(a[1].u_obj);
    cpFloat r = a[2].u_obj == MP_OBJ_NULL ? 0 : get_f(a[2].u_obj);
    return shape_finish(PM_TYPE_REF(pm_poly_type), cpBoxShapeNew(b, size.x, size.y, r), a[0].u_obj);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(poly_create_box_fun, 1, poly_create_box);
static MP_DEFINE_CONST_STATICMETHOD_OBJ(poly_create_box_obj, MP_ROM_PTR(&poly_create_box_fun));

static mp_obj_t shape_del(mp_obj_t self_in) {
    pm_shape_t *o = MP_OBJ_TO_PTR(self_in);
    if (o->tok != NULL) {
        pm_token_t *t = o->tok;
        o->tok = NULL;
        tok_release(t);
    } else if (o->s != NULL) {
        cpShapeFree(o->s);
    }
    o->s = NULL;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(shape_del_obj, shape_del);

static cpShape *shape_of(mp_obj_t o) {
    pm_shape_t *s = MP_OBJ_TO_PTR(o);
    if (s->s == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("the Shape was deleted"));
    }
    return s->s;
}

static void shape_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    pm_shape_t *o = MP_OBJ_TO_PTR(self_in);
    cpShape *s = shape_of(self_in);
    const mp_obj_type_t *type = mp_obj_get_type(self_in);
    bool load = dest[0] == MP_OBJ_NULL;
    mp_obj_t v = dest[1];
    #define SP_F(name, get, set) \
    if (attr == name) { \
        if (load) { dest[0] = PF(get(s)); } else { set(s, get_f(v)); dest[0] = MP_OBJ_NULL; } \
        return; }
    SP_F(MP_QSTR_elasticity, cpShapeGetElasticity, cpShapeSetElasticity)
    SP_F(MP_QSTR_friction, cpShapeGetFriction, cpShapeSetFriction)
    SP_F(MP_QSTR_mass, cpShapeGetMass, cpShapeSetMass)
    SP_F(MP_QSTR_density, cpShapeGetDensity, cpShapeSetDensity)
    if (attr == MP_QSTR_collision_type) {
        if (load) {
            dest[0] = mp_obj_new_int_from_uint((mp_uint_t)cpShapeGetCollisionType(s));
        } else {
            cpShapeSetCollisionType(s, (cpCollisionType)mp_obj_get_int_truncated(v));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_sensor) {
        if (load) {
            dest[0] = mp_obj_new_bool(cpShapeGetSensor(s));
        } else {
            cpShapeSetSensor(s, mp_obj_is_true(v));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_filter) {
        if (load) {
            dest[0] = new_filter(cpShapeGetFilter(s));
        } else {
            cpShapeSetFilter(s, get_filter(v));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_surface_velocity) {
        if (load) {
            dest[0] = new_vec(cpShapeGetSurfaceVelocity(s));
        } else {
            cpShapeSetSurfaceVelocity(s, get_vec(v));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_body) {
        if (load) {
            dest[0] = o->body;
        } else {
            if (o->tok != NULL) {
                mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("remove the Shape from its Space first"));
            }
            cpShapeSetBody(s, body_or_null(v));
            o->body = v;
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_radius) {
        if (type == PM_TYPE_REF(pm_circle_type)) {
            if (load) {
                dest[0] = PF(cpCircleShapeGetRadius(s));
            } else {
                cpCircleShapeSetRadius(s, get_f(v));
                dest[0] = MP_OBJ_NULL;
            }
        } else if (type == PM_TYPE_REF(pm_segment_type)) {
            if (load) {
                dest[0] = PF(cpSegmentShapeGetRadius(s));
            } else {
                cpSegmentShapeSetEndpoints(s, cpSegmentShapeGetA(s), cpSegmentShapeGetB(s));
                cpSegmentShapeSetRadius(s, get_f(v));
                dest[0] = MP_OBJ_NULL;
            }
        } else {
            if (load) {
                dest[0] = PF(cpPolyShapeGetRadius(s));
            } else {
                cpPolyShapeSetRadius(s, get_f(v));
                dest[0] = MP_OBJ_NULL;
            }
        }
        return;
    }
    if (type == PM_TYPE_REF(pm_circle_type) && attr == MP_QSTR_offset) {
        if (load) {
            dest[0] = new_vec(cpCircleShapeGetOffset(s));
        } else {
            cpCircleShapeSetOffset(s, get_vec(v));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (type == PM_TYPE_REF(pm_segment_type) && (attr == MP_QSTR_a || attr == MP_QSTR_b)) {
        if (load) {
            dest[0] = new_vec(attr == MP_QSTR_a ? cpSegmentShapeGetA(s) : cpSegmentShapeGetB(s));
        } else {
            cpVect pa = attr == MP_QSTR_a ? get_vec(v) : cpSegmentShapeGetA(s);
            cpVect pb = attr == MP_QSTR_b ? get_vec(v) : cpSegmentShapeGetB(s);
            cpSegmentShapeSetEndpoints(s, pa, pb);
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (!load) {
        return;
    }
    if (attr == MP_QSTR_area) {
        dest[0] = PF(cpShapeGetArea(s));
    } else if (attr == MP_QSTR_moment) {
        dest[0] = PF(cpShapeGetMoment(s));
    } else if (attr == MP_QSTR_center_of_gravity) {
        dest[0] = new_vec(cpShapeGetCenterOfGravity(s));
    } else if (attr == MP_QSTR_space) {
        dest[0] = o->space;
    } else if (attr == MP_QSTR_bb) {
        cpBB bb = cpShapeCacheBB(s);
        mp_obj_t items[4] = {PF(bb.l), PF(bb.b), PF(bb.r), PF(bb.t)};
        dest[0] = mp_obj_new_tuple(4, items);
    } else if (type == PM_TYPE_REF(pm_segment_type) && attr == MP_QSTR_normal) {
        dest[0] = new_vec(cpSegmentShapeGetNormal(s));
    } else {
        dest[1] = MP_OBJ_SENTINEL;
    }
    #undef SP_F
}

static mp_obj_t poly_get_vertices(mp_obj_t self_in) {
    cpShape *s = shape_of(self_in);
    mp_obj_t list = mp_obj_new_list(0, NULL);
    int n = cpPolyShapeGetCount(s);
    for (int i = 0; i < n; i++) {
        mp_obj_list_append(list, new_vec(cpPolyShapeGetVert(s, i)));
    }
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_1(poly_get_vertices_obj, poly_get_vertices);

static mp_obj_t shape_cache_bb(mp_obj_t self_in) {
    cpBB bb = cpShapeCacheBB(shape_of(self_in));
    mp_obj_t items[4] = {PF(bb.l), PF(bb.b), PF(bb.r), PF(bb.t)};
    return mp_obj_new_tuple(4, items);
}
static MP_DEFINE_CONST_FUN_OBJ_1(shape_cache_bb_obj, shape_cache_bb);

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t shape_locals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_cache_bb), MP_ROM_PTR(&shape_cache_bb_obj)},
    {MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&shape_del_obj)},
};
static MP_DEFINE_CONST_DICT(shape_locals, shape_locals_table);

static const mp_rom_map_elem_t poly_locals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_create_box), MP_ROM_PTR(&poly_create_box_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_vertices), MP_ROM_PTR(&poly_get_vertices_obj)},
    {MP_ROM_QSTR(MP_QSTR_cache_bb), MP_ROM_PTR(&shape_cache_bb_obj)},
    {MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&shape_del_obj)},
};
static MP_DEFINE_CONST_DICT(poly_locals, poly_locals_table);
#endif

static mp_obj_t shape_abstract(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    mp_raise_TypeError(MP_ERROR_TEXT("use Circle, Segment or Poly"));
    #if defined(MICROPY_ENABLE_DYNRUNTIME) && MICROPY_ENABLE_DYNRUNTIME
    return MP_OBJ_NULL;
    #endif
}

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
MP_DEFINE_CONST_OBJ_TYPE(
    pm_shape_type, MP_QSTR_Shape, MP_TYPE_FLAG_NONE,
    make_new, shape_abstract);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_circle_type, MP_QSTR_Circle, MP_TYPE_FLAG_NONE,
    make_new, circle_make_new,
    attr, shape_attr,
    parent, &pm_shape_type,
    locals_dict, &shape_locals);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_segment_type, MP_QSTR_Segment, MP_TYPE_FLAG_NONE,
    make_new, segment_make_new,
    attr, shape_attr,
    parent, &pm_shape_type,
    locals_dict, &shape_locals);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_poly_type, MP_QSTR_Poly, MP_TYPE_FLAG_NONE,
    make_new, poly_make_new,
    attr, shape_attr,
    parent, &pm_shape_type,
    locals_dict, &poly_locals);
#endif

// --- Constraints --------------------------------------------------------------

typedef enum { C_PIN, C_SLIDE, C_PIVOT, C_SPRING, C_MOTOR } cons_kind_t;

static mp_obj_t cons_finish(const mp_obj_type_t *type, cpConstraint *c, mp_obj_t a, mp_obj_t b) {
    pm_cons_t *o;
    PYMUNK_INIT_OR_CLEANUP((PM_ALLOC_CHECK(), o = PM_OBJ_ALLOC(pm_cons_t, type)), cpConstraintFree(c));
    o->c = c;
    o->tok = NULL;
    o->space = mp_const_none;
    o->a = a;
    o->b = b;
    cpConstraintSetUserData(c, o);
    return MP_OBJ_FROM_PTR(o);
}

static cpBody *cons_body(mp_obj_t o) {
    pm_body_t *b = need(o, PM_TYPE_REF(pm_body_type), MP_QSTR_Body);
    return body_of(MP_OBJ_FROM_PTR(b));
}

static cpVect opt_vec(mp_obj_t o) {
    return o == MP_OBJ_NULL ? cpvzero : get_vec(o);
}

static mp_obj_t pin_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_a, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_b, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_anchor_a, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_anchor_b, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[4];
    parse_args(n_args, all_args, n_kw, 4, allowed, a);
    cpConstraint *c = cpPinJointNew(cons_body(a[0].u_obj), cons_body(a[1].u_obj), opt_vec(a[2].u_obj),
        opt_vec(a[3].u_obj));
    return cons_finish(type, c, a[0].u_obj, a[1].u_obj);
}

static mp_obj_t slide_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_a, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_b, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_anchor_a, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_anchor_b, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_min, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_max, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[6];
    parse_args(n_args, all_args, n_kw, 6, allowed, a);
    cpConstraint *c = cpSlideJointNew(cons_body(a[0].u_obj), cons_body(a[1].u_obj), get_vec(a[2].u_obj),
        get_vec(a[3].u_obj), get_f(a[4].u_obj), get_f(a[5].u_obj));
    return cons_finish(type, c, a[0].u_obj, a[1].u_obj);
}

// PivotJoint(a, b, pivot) or PivotJoint(a, b, anchor_a, anchor_b)
static mp_obj_t pivot_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    if (n_kw != 0 || n_args < 3 || n_args > 4) {
        mp_raise_TypeError(MP_ERROR_TEXT("PivotJoint(a, b, pivot) or (a, b, anchor_a, anchor_b)"));
    }
    cpBody *a = cons_body(args[0]), *b = cons_body(args[1]);
    cpConstraint *c = n_args == 3 ? cpPivotJointNew(a, b, get_vec(args[2])) :
        cpPivotJointNew2(a, b, get_vec(args[2]), get_vec(args[3]));
    return cons_finish(type, c, args[0], args[1]);
}

static mp_obj_t spring_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_a, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_b, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_anchor_a, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_anchor_b, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_rest_length, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_stiffness, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_damping, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[7];
    parse_args(n_args, all_args, n_kw, 7, allowed, a);
    cpConstraint *c = cpDampedSpringNew(cons_body(a[0].u_obj), cons_body(a[1].u_obj), get_vec(a[2].u_obj),
        get_vec(a[3].u_obj), get_f(a[4].u_obj), get_f(a[5].u_obj), get_f(a[6].u_obj));
    return cons_finish(type, c, a[0].u_obj, a[1].u_obj);
}

static mp_obj_t motor_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_a, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_b, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_rate, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[3];
    parse_args(n_args, all_args, n_kw, 3, allowed, a);
    cpConstraint *c = cpSimpleMotorNew(cons_body(a[0].u_obj), cons_body(a[1].u_obj), get_f(a[2].u_obj));
    return cons_finish(type, c, a[0].u_obj, a[1].u_obj);
}

static mp_obj_t cons_del(mp_obj_t self_in) {
    pm_cons_t *o = MP_OBJ_TO_PTR(self_in);
    if (o->tok != NULL) {
        pm_token_t *t = o->tok;
        o->tok = NULL;
        tok_release(t);
    } else if (o->c != NULL) {
        cpConstraintFree(o->c);
    }
    o->c = NULL;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(cons_del_obj, cons_del);

static cons_kind_t cons_kind(cpConstraint *c) {
    if (cpConstraintIsPinJoint(c)) {
        return C_PIN;
    } else if (cpConstraintIsSlideJoint(c)) {
        return C_SLIDE;
    } else if (cpConstraintIsPivotJoint(c)) {
        return C_PIVOT;
    } else if (cpConstraintIsDampedSpring(c)) {
        return C_SPRING;
    }
    return C_MOTOR;
}

static void cons_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    pm_cons_t *o = MP_OBJ_TO_PTR(self_in);
    cpConstraint *c = o->c;
    if (c == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("the Constraint was deleted"));
    }
    cons_kind_t kind = cons_kind(c);
    bool load = dest[0] == MP_OBJ_NULL;
    mp_obj_t v = dest[1];
    #define CP_F(name, get, set) \
    if (attr == name) { \
        if (load) { dest[0] = PF(get(c)); } else { set(c, get_f(v)); dest[0] = MP_OBJ_NULL; } \
        return; }
    CP_F(MP_QSTR_max_force, cpConstraintGetMaxForce, cpConstraintSetMaxForce)
    CP_F(MP_QSTR_error_bias, cpConstraintGetErrorBias, cpConstraintSetErrorBias)
    CP_F(MP_QSTR_max_bias, cpConstraintGetMaxBias, cpConstraintSetMaxBias)
    if (attr == MP_QSTR_collide_bodies) {
        if (load) {
            dest[0] = mp_obj_new_bool(cpConstraintGetCollideBodies(c));
        } else {
            cpConstraintSetCollideBodies(c, mp_obj_is_true(v));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (kind == C_PIN || kind == C_SLIDE || kind == C_PIVOT || kind == C_SPRING) {
        bool is_a = attr == MP_QSTR_anchor_a;
        if (is_a || attr == MP_QSTR_anchor_b) {
            cpVect cur;
            switch (kind) {
                case C_PIN:
                    cur = is_a ? cpPinJointGetAnchorA(c) : cpPinJointGetAnchorB(c);
                    break;
                case C_SLIDE:
                    cur = is_a ? cpSlideJointGetAnchorA(c) : cpSlideJointGetAnchorB(c);
                    break;
                case C_PIVOT:
                    cur = is_a ? cpPivotJointGetAnchorA(c) : cpPivotJointGetAnchorB(c);
                    break;
                default:
                    cur = is_a ? cpDampedSpringGetAnchorA(c) : cpDampedSpringGetAnchorB(c);
                    break;
            }
            if (load) {
                dest[0] = new_vec(cur);
            } else {
                cpVect n = get_vec(v);
                switch (kind) {
                    case C_PIN:
                        is_a ? cpPinJointSetAnchorA(c, n) : cpPinJointSetAnchorB(c, n);
                        break;
                    case C_SLIDE:
                        is_a ? cpSlideJointSetAnchorA(c, n) : cpSlideJointSetAnchorB(c, n);
                        break;
                    case C_PIVOT:
                        is_a ? cpPivotJointSetAnchorA(c, n) : cpPivotJointSetAnchorB(c, n);
                        break;
                    default:
                        is_a ? cpDampedSpringSetAnchorA(c, n) : cpDampedSpringSetAnchorB(c, n);
                        break;
                }
                dest[0] = MP_OBJ_NULL;
            }
            return;
        }
    }
    switch (kind) {
        case C_PIN:
            CP_F(MP_QSTR_distance, cpPinJointGetDist, cpPinJointSetDist)
            break;
        case C_SLIDE:
            CP_F(MP_QSTR_min, cpSlideJointGetMin, cpSlideJointSetMin)
            CP_F(MP_QSTR_max, cpSlideJointGetMax, cpSlideJointSetMax)
            break;
        case C_SPRING:
            CP_F(MP_QSTR_rest_length, cpDampedSpringGetRestLength, cpDampedSpringSetRestLength)
            CP_F(MP_QSTR_stiffness, cpDampedSpringGetStiffness, cpDampedSpringSetStiffness)
            CP_F(MP_QSTR_damping, cpDampedSpringGetDamping, cpDampedSpringSetDamping)
            break;
        case C_MOTOR:
            CP_F(MP_QSTR_rate, cpSimpleMotorGetRate, cpSimpleMotorSetRate)
            break;
        default:
            break;
    }
    if (!load) {
        return;
    }
    if (attr == MP_QSTR_a) {
        dest[0] = o->a;
    } else if (attr == MP_QSTR_b) {
        dest[0] = o->b;
    } else if (attr == MP_QSTR_impulse) {
        dest[0] = PF(cpConstraintGetImpulse(c));
    } else if (attr == MP_QSTR_space) {
        dest[0] = o->space;
    } else {
        dest[1] = MP_OBJ_SENTINEL;
    }
    #undef CP_F
}

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t cons_locals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&cons_del_obj)},
};
static MP_DEFINE_CONST_DICT(cons_locals, cons_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_cons_type, MP_QSTR_Constraint, MP_TYPE_FLAG_NONE,
    make_new, shape_abstract);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_pin_type, MP_QSTR_PinJoint, MP_TYPE_FLAG_NONE,
    make_new, pin_make_new,
    attr, cons_attr,
    parent, &pm_cons_type,
    locals_dict, &cons_locals);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_slide_type, MP_QSTR_SlideJoint, MP_TYPE_FLAG_NONE,
    make_new, slide_make_new,
    attr, cons_attr,
    parent, &pm_cons_type,
    locals_dict, &cons_locals);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_pivot_type, MP_QSTR_PivotJoint, MP_TYPE_FLAG_NONE,
    make_new, pivot_make_new,
    attr, cons_attr,
    parent, &pm_cons_type,
    locals_dict, &cons_locals);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_spring_type, MP_QSTR_DampedSpring, MP_TYPE_FLAG_NONE,
    make_new, spring_make_new,
    attr, cons_attr,
    parent, &pm_cons_type,
    locals_dict, &cons_locals);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_motor_type, MP_QSTR_SimpleMotor, MP_TYPE_FLAG_NONE,
    make_new, motor_make_new,
    attr, cons_attr,
    parent, &pm_cons_type,
    locals_dict, &cons_locals);
#endif

// --- Arbiter and collision handlers --------------------------------------------

static void arb_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    pm_arb_t *o = MP_OBJ_TO_PTR(self_in);
    if (o->arb == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("an Arbiter is valid only inside its callback"));
    }
    cpArbiter *arb = o->arb;
    bool load = dest[0] == MP_OBJ_NULL;
    if (attr == MP_QSTR_process_collision) {
        if (load) {
            dest[0] = mp_obj_new_bool(o->process);
        } else {
            o->process = mp_obj_is_true(dest[1]);
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_restitution || attr == MP_QSTR_friction) {
        bool rest = attr == MP_QSTR_restitution;
        if (load) {
            dest[0] = PF(rest ? cpArbiterGetRestitution(arb) : cpArbiterGetFriction(arb));
        } else {
            cpFloat f = get_f(dest[1]);
            rest ? cpArbiterSetRestitution(arb, f) : cpArbiterSetFriction(arb, f);
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_surface_velocity) {
        if (load) {
            dest[0] = new_vec(cpArbiterGetSurfaceVelocity(arb));
        } else {
            cpArbiterSetSurfaceVelocity(arb, get_vec(dest[1]));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (!load) {
        return;
    }
    if (attr == MP_QSTR_shapes) {
        cpShape *a, *b;
        cpArbiterGetShapes(arb, &a, &b);
        dest[0] = vec_tuple2(from_userdata(cpShapeGetUserData(a)), from_userdata(cpShapeGetUserData(b)));
    } else if (attr == MP_QSTR_is_first_contact) {
        dest[0] = mp_obj_new_bool(cpArbiterIsFirstContact(arb));
    } else if (attr == MP_QSTR_is_removal) {
        dest[0] = mp_obj_new_bool(cpArbiterIsRemoval(arb));
    } else if (attr == MP_QSTR_total_impulse) {
        dest[0] = new_vec(cpArbiterTotalImpulse(arb));
    } else if (attr == MP_QSTR_total_ke) {
        dest[0] = PF(cpArbiterTotalKE(arb));
    } else if (attr == MP_QSTR_normal) {
        dest[0] = new_vec(cpArbiterGetNormal(arb));
    } else {
        dest[1] = MP_OBJ_SENTINEL;
    }
}

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
MP_DEFINE_CONST_OBJ_TYPE(
    pm_arb_type, MP_QSTR_Arbiter, MP_TYPE_FLAG_NONE,
    attr, arb_attr);
#endif

enum { H_BEGIN, H_PRE, H_POST, H_SEP, H_DATA, H_N };

// Runs one Python callback for Chipmunk. An exception can't cross cpSpaceStep,
// so it waits in the Space and step() raises it once Chipmunk is done.
static bool call_handler(cpArbiter *arb, cpSpace *sp, cpDataPointer ud, int which) {
    pm_space_t *space = cpSpaceGetUserData(sp);
    mp_obj_tuple_t *slots = MP_OBJ_TO_PTR(ud);
    mp_obj_t fn = slots->items[which];
    if (fn == mp_const_none || space->exc != MP_OBJ_NULL) {
        return true;
    }
    pm_arb_t *volatile a = NULL;
    bool ok = true;
    nlr_buf_t nlr;
    if (nlr_push(&nlr) == 0) {
        a = space->spare_arbiters;
        if (a == NULL) {
            pymunk_allocation_failed();
        }
        space->spare_arbiters = a->next;
        space->spare_arbiter_count--;
        a->next = NULL;
        a->arb = arb;
        a->process = true;
        mp_obj_t args[3] = {MP_OBJ_FROM_PTR(a), MP_OBJ_FROM_PTR(space), slots->items[H_DATA]};
        mp_obj_t r = mp_call_function_n_kw(fn, 3, 0, args);
        nlr_pop();
        ok = a->process && r != mp_const_false;
    } else {
        space->exc = MP_OBJ_FROM_PTR(nlr.ret_val);
    }
    if (a != NULL) {
        a->arb = NULL;
    }
    return ok;
}

static cpBool cb_begin(cpArbiter *arb, cpSpace *sp, cpDataPointer ud) {
    return call_handler(arb, sp, ud, H_BEGIN);
}
static cpBool cb_pre(cpArbiter *arb, cpSpace *sp, cpDataPointer ud) {
    return call_handler(arb, sp, ud, H_PRE);
}
static void cb_post(cpArbiter *arb, cpSpace *sp, cpDataPointer ud) {
    call_handler(arb, sp, ud, H_POST);
}
static void cb_sep(cpArbiter *arb, cpSpace *sp, cpDataPointer ud) {
    call_handler(arb, sp, ud, H_SEP);
}

static void handler_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    pm_handler_t *h = MP_OBJ_TO_PTR(self_in);
    mp_obj_tuple_t *slots = MP_OBJ_TO_PTR(h->slots);
    int i = attr == MP_QSTR_begin ? H_BEGIN : attr == MP_QSTR_pre_solve ? H_PRE : attr == MP_QSTR_post_solve ? H_POST :
        attr == MP_QSTR_separate ? H_SEP : attr == MP_QSTR_data ? H_DATA : -1;
    if (i < 0) {
        return;
    }
    if (dest[0] == MP_OBJ_NULL) {
        dest[0] = slots->items[i];
    } else {
        slots->items[i] = dest[1];
        dest[0] = MP_OBJ_NULL;
    }
}

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
MP_DEFINE_CONST_OBJ_TYPE(
    pm_handler_type, MP_QSTR_CollisionHandler, MP_TYPE_FLAG_NONE,
    attr, handler_attr);
#endif

// --- Query results ------------------------------------------------------------

static mp_obj_t info_new(const mp_obj_type_t *type, mp_obj_t shape, mp_obj_t point, mp_obj_t a, mp_obj_t b) {
    pm_info_t *o = mp_obj_malloc(pm_info_t, type);
    o->shape = shape;
    o->point = point;
    o->a = a;
    o->b = b;
    return MP_OBJ_FROM_PTR(o);
}

static void info_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    if (dest[0] != MP_OBJ_NULL) {
        return;
    }
    pm_info_t *o = MP_OBJ_TO_PTR(self_in);
    bool point_info = mp_obj_get_type(self_in) == PM_TYPE_REF(pm_pointinfo_type);
    if (attr == MP_QSTR_shape) {
        dest[0] = o->shape;
    } else if (attr == MP_QSTR_point) {
        dest[0] = o->point;
    } else if (point_info && attr == MP_QSTR_distance) {
        dest[0] = o->a;
    } else if (point_info && attr == MP_QSTR_gradient) {
        dest[0] = o->b;
    } else if (!point_info && attr == MP_QSTR_normal) {
        dest[0] = o->a;
    } else if (!point_info && attr == MP_QSTR_alpha) {
        dest[0] = o->b;
    }
}

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
MP_DEFINE_CONST_OBJ_TYPE(
    pm_pointinfo_type, MP_QSTR_PointQueryInfo, MP_TYPE_FLAG_NONE,
    attr, info_attr);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_seginfo_type, MP_QSTR_SegmentQueryInfo, MP_TYPE_FLAG_NONE,
    attr, info_attr);
#endif

// --- Space --------------------------------------------------------------------

static cpSpace *space_of(mp_obj_t o) {
    pm_space_t *s = MP_OBJ_TO_PTR(o);
    if (s->sp == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("the Space was deleted"));
    }
    return s->sp;
}

static mp_obj_t space_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    mp_arg_check_num(n_args, n_kw, 0, 1, false);   // Space(threaded=False) is accepted and ignored
    pm_space_t *o = PM_OBJ_ALLOC(pm_space_t, type);
    o->sp = NULL;
    o->tok = NULL;
    o->bodies = mp_const_none;
    o->shapes = mp_const_none;
    o->constraints = mp_const_none;
    o->handlers = mp_const_none;
    o->static_body = mp_const_none;
    o->exc = MP_OBJ_NULL;
    o->spare_arbiters = NULL;
    o->spare_arbiter_count = 0;
    o->bodies = mp_obj_new_list(0, NULL);
    o->shapes = mp_obj_new_list(0, NULL);
    o->constraints = mp_obj_new_list(0, NULL);
    o->handlers = mp_obj_new_list(0, NULL);
    pm_token_t *t = cpcalloc(1, sizeof(pm_token_t));
    PYMUNK_INIT_OR_CLEANUP(t->sp = cpSpaceNew(), cpfree(t));
    t->live = 1;
    o->sp = t->sp;
    o->tok = t;
    cpSpaceSetUserData(o->sp, o);
    return MP_OBJ_FROM_PTR(o);
}

static mp_obj_t space_del(mp_obj_t self_in) {
    pm_space_t *o = MP_OBJ_TO_PTR(self_in);
    if (o->tok != NULL) {
        pm_token_t *t = o->tok;
        o->tok = NULL;
        o->sp = NULL;
        tok_release(t);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(space_del_obj, space_del);

static mp_obj_list_t *list_reserve_one(mp_obj_t list) {
    mp_obj_list_t *l = MP_OBJ_TO_PTR(list);
    if (l->len == l->alloc) {
        size_t capacity = l->alloc ? l->alloc * 2 : 4;
        PM_ALLOC_CHECK();
        mp_obj_t *items = m_renew(mp_obj_t, l->items, l->alloc, capacity);
        memset(items + l->len, 0, (capacity - l->len) * sizeof(*items));
        l->items = items;
        l->alloc = capacity;
    }
    return l;
}

static void list_remove(mp_obj_t list, mp_obj_t item) {
    mp_obj_list_t *l = MP_OBJ_TO_PTR(list);
    for (size_t i = 0; i < l->len; i++) {
        if (l->items[i] == item) {
            // The native removal is already committed. Keep this allocation-free.
            l->len--;
            memmove(l->items + i, l->items + i + 1, (l->len - i) * sizeof(*l->items));
            l->items[l->len] = MP_OBJ_NULL;
            return;
        }
    }
}

static void check_unlocked(cpSpace *sp) {
    if (cpSpaceIsLocked(sp)) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("the Space is locked: change it after step() returns"));
    }
}

static void reserve_callback_arbiters(pm_space_t *space, size_t count) {
    if (((mp_obj_list_t *)MP_OBJ_TO_PTR(space->handlers))->len == 0) {
        return;
    }
    // Keep unused wrappers up to this operation's demand, so a small
    // step after a large one lets the Python heap reclaim the difference.
    while (space->spare_arbiter_count > count) {
        space->spare_arbiters = space->spare_arbiters->next;
        space->spare_arbiter_count--;
    }
    while (space->spare_arbiter_count < count) {
        PM_ALLOC_CHECK();
        pm_arb_t *arb = mp_obj_malloc(pm_arb_t, PM_TYPE_REF(pm_arb_type));
        arb->arb = NULL;
        arb->next = space->spare_arbiters;
        space->spare_arbiters = arb;
        space->spare_arbiter_count++;
    }
}

static mp_obj_t space_add_one(pm_space_t *s, mp_obj_t obj) {
    cpSpace *sp = s->sp;
    check_unlocked(sp);
    mp_obj_t self = MP_OBJ_FROM_PTR(s);
    pm_body_t *b = native(obj, PM_TYPE_REF(pm_body_type));
    if (b != NULL) {
        if (b->tok != NULL || b->space != mp_const_none || !b->owned) {
            mp_raise_ValueError(MP_ERROR_TEXT("the Body is already in a Space"));
        }
        mp_obj_list_t *items = list_reserve_one(s->bodies);
        tok_reserve(s->tok);
        cpSpaceAddBody(sp, b->b);
        tok_add(s->tok, b->b, K_BODY);
        b->tok = s->tok;
        s->tok->live++;
        b->space = self;
        items->items[items->len++] = obj;
        return mp_const_none;
    }
    pm_shape_t *sh = as_shape(obj);
    if (sh != NULL) {
        if (sh->tok != NULL) {
            mp_raise_ValueError(MP_ERROR_TEXT("the Shape is already in a Space"));
        }
        if (sh->body == mp_const_none) {
            mp_raise_ValueError(MP_ERROR_TEXT("the Shape has no Body"));
        }
        pm_body_t *sb = MP_OBJ_TO_PTR(sh->body);
        if (cpBodyGetSpace(sb->b) != sp) {
            mp_raise_ValueError(MP_ERROR_TEXT("add the Shape's Body to the Space first"));
        }
        mp_obj_list_t *items = list_reserve_one(s->shapes);
        tok_reserve(s->tok);
        cpSpaceAddShape(sp, sh->s);
        tok_add(s->tok, sh->s, K_SHAPE);
        sh->tok = s->tok;
        s->tok->live++;
        sh->space = self;
        items->items[items->len++] = obj;
        return mp_const_none;
    }
    pm_cons_t *c = as_cons(obj);
    if (c != NULL) {
        if (c->tok != NULL) {
            mp_raise_ValueError(MP_ERROR_TEXT("the Constraint is already in a Space"));
        }
        pm_body_t *ca = MP_OBJ_TO_PTR(c->a), *cb = MP_OBJ_TO_PTR(c->b);
        if (cpBodyGetSpace(ca->b) != sp || cpBodyGetSpace(cb->b) != sp) {
            mp_raise_ValueError(MP_ERROR_TEXT("add the Constraint's Bodies to the Space first"));
        }
        mp_obj_list_t *items = list_reserve_one(s->constraints);
        tok_reserve(s->tok);
        cpSpaceAddConstraint(sp, c->c);
        tok_add(s->tok, c->c, K_CONSTRAINT);
        c->tok = s->tok;
        s->tok->live++;
        c->space = self;
        items->items[items->len++] = obj;
        return mp_const_none;
    }
    mp_raise_TypeError(MP_ERROR_TEXT("add a Body, Shape or Constraint"));
}

static mp_obj_t space_add(size_t n_args, const mp_obj_t *args) {
    space_of(args[0]);
    for (size_t i = 1; i < n_args; i++) {
        space_add_one(MP_OBJ_TO_PTR(args[0]), args[i]);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR(space_add_obj, 1, space_add);

// A separate callback can run inside a remove; its exception waits in the Space
// and leaves from the call that caused it, not from the next step().
static void raise_pending(pm_space_t *s) {
    if (s->exc != MP_OBJ_NULL) {
        mp_obj_t e = s->exc;
        s->exc = MP_OBJ_NULL;
        nlr_raise(e);
    }
}

static void space_remove_one(pm_space_t *s, mp_obj_t obj) {
    cpSpace *sp = s->sp;
    check_unlocked(sp);
    mp_obj_t self = MP_OBJ_FROM_PTR(s);
    pm_body_t *b = native(obj, PM_TYPE_REF(pm_body_type));
    if (b != NULL) {
        if (b->space != self || b->tok == NULL) {
            mp_raise_ValueError(MP_ERROR_TEXT("the Body is not in this Space"));
        }
        cpSpaceRemoveBody(sp, b->b);
        tok_del(s->tok, b->b);
        b->tok = NULL;
        b->space = mp_const_none;
        s->tok->live--;
        list_remove(s->bodies, obj);
        raise_pending(s);
        return;
    }
    pm_shape_t *sh = as_shape(obj);
    if (sh != NULL) {
        if (sh->space != self || sh->tok == NULL) {
            mp_raise_ValueError(MP_ERROR_TEXT("the Shape is not in this Space"));
        }
        // A removal can call both wildcard separate handlers for each arbiter,
        // including contacts restored when it wakes a sleeping body.
        reserve_callback_arbiters(s, 2 * (size_t)(sp->arbiterCapacity - sp->pooledArbiters->num));
        cpSpaceRemoveShape(sp, sh->s);
        tok_del(s->tok, sh->s);
        sh->tok = NULL;
        sh->space = mp_const_none;
        s->tok->live--;
        list_remove(s->shapes, obj);
        raise_pending(s);
        return;
    }
    pm_cons_t *c = as_cons(obj);
    if (c != NULL) {
        if (c->space != self || c->tok == NULL) {
            mp_raise_ValueError(MP_ERROR_TEXT("the Constraint is not in this Space"));
        }
        cpSpaceRemoveConstraint(sp, c->c);
        tok_del(s->tok, c->c);
        c->tok = NULL;
        c->space = mp_const_none;
        s->tok->live--;
        list_remove(s->constraints, obj);
        raise_pending(s);
        return;
    }
    mp_raise_TypeError(MP_ERROR_TEXT("remove a Body, Shape or Constraint"));
}

static mp_obj_t space_remove(size_t n_args, const mp_obj_t *args) {
    space_of(args[0]);
    for (size_t i = 1; i < n_args; i++) {
        space_remove_one(MP_OBJ_TO_PTR(args[0]), args[i]);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR(space_remove_obj, 1, space_remove);

static mp_obj_t space_step(mp_obj_t self_in, mp_obj_t dt) {
    pm_space_t *s = MP_OBJ_TO_PTR(self_in);
    cpSpace *sp = space_of(self_in);
    check_unlocked(sp);
    cpFloat seconds = get_f(dt);
    nlr_buf_t nlr;
    if (nlr_push(&nlr) == 0) {
        bool callbacks = ((mp_obj_list_t *)MP_OBJ_TO_PTR(s->handlers))->len != 0;
        size_t arbiters = cpSpacePrepareStep(sp, seconds, callbacks);
        // Begin, pre-solve, post-solve and separate can each call two wildcards.
        reserve_callback_arbiters(s, 8 * arbiters);
        nlr_pop();
    } else {
        cpSpaceAbortStep(sp);
        s->spare_arbiters = NULL;
        s->spare_arbiter_count = 0;
        PYMUNK_RERAISE(nlr.ret_val);
    }
    cpSpaceStep(sp, seconds);
    raise_pending(s);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(space_step_obj, space_step);

static mp_obj_t space_point_query_nearest(size_t n_args, const mp_obj_t *pos, mp_map_t *kw) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_self, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_point, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_max_distance, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_shape_filter, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[4];
    mp_arg_parse_all(n_args, pos, kw, 4, allowed, a);
    cpSpace *sp = space_of(a[0].u_obj);
    cpPointQueryInfo info;
    cpShape *hit = cpSpacePointQueryNearest(sp, get_vec(a[1].u_obj), get_f(a[2].u_obj), get_filter(a[3].u_obj), &info);
    if (hit == NULL) {
        return mp_const_none;
    }
    return info_new(PM_TYPE_REF(pm_pointinfo_type), from_userdata(cpShapeGetUserData(hit)), new_vec(info.point),
        PF(info.distance), new_vec(info.gradient));
}
static MP_DEFINE_CONST_FUN_OBJ_KW(space_point_query_nearest_obj, 3, space_point_query_nearest);

static mp_obj_t space_segment_query_first(size_t n_args, const mp_obj_t *pos, mp_map_t *kw) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_self, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_start, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_end, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_radius, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_shape_filter, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[5];
    mp_arg_parse_all(n_args, pos, kw, 5, allowed, a);
    cpSpace *sp = space_of(a[0].u_obj);
    cpSegmentQueryInfo info;
    cpShape *hit = cpSpaceSegmentQueryFirst(sp, get_vec(a[1].u_obj), get_vec(a[2].u_obj), get_f(a[3].u_obj),
        get_filter(a[4].u_obj), &info);
    if (hit == NULL) {
        return mp_const_none;
    }
    return info_new(PM_TYPE_REF(pm_seginfo_type), from_userdata(cpShapeGetUserData(hit)), new_vec(info.point),
        new_vec(info.normal), PF(info.alpha));
}
static MP_DEFINE_CONST_FUN_OBJ_KW(space_segment_query_first_obj, 3, space_segment_query_first);

// The handler for a pair of collision types: None is a wildcard.
static mp_obj_t space_handler(mp_obj_t self_in, mp_obj_t ta, mp_obj_t tb, const mp_obj_t *fns, mp_obj_t data) {
    pm_space_t *s = MP_OBJ_TO_PTR(self_in);
    cpSpace *sp = space_of(self_in);
    check_unlocked(sp);
    mp_obj_t items[H_N] = {fns[0], fns[1], fns[2], fns[3], data};
    PM_ALLOC_CHECK();
    mp_obj_t slots = mp_obj_new_tuple(H_N, items);
    mp_obj_list_t *handlers = list_reserve_one(s->handlers);
    cpCollisionHandler *h;
    if (ta == mp_const_none && tb == mp_const_none) {
        h = cpSpaceAddDefaultCollisionHandler(sp);
    } else if (ta == mp_const_none || tb == mp_const_none) {
        h = cpSpaceAddWildcardHandler(sp, (cpCollisionType)mp_obj_get_int_truncated(ta == mp_const_none ? tb : ta));
    } else {
        h = cpSpaceAddCollisionHandler(sp, (cpCollisionType)mp_obj_get_int_truncated(ta),
            (cpCollisionType)mp_obj_get_int_truncated(tb));
    }
    handlers->items[handlers->len++] = slots;  // The callbacks stay alive with the Space.
    h->userData = MP_OBJ_TO_PTR(slots);
    h->beginFunc = cb_begin;
    h->preSolveFunc = cb_pre;
    h->postSolveFunc = cb_post;
    h->separateFunc = cb_sep;
    return slots;
}

static mp_obj_t space_on_collision(size_t n_args, const mp_obj_t *pos, mp_map_t *kw) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_self, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_collision_type_a, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_collision_type_b, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_begin, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_pre_solve, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_post_solve, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_separate, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_data, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[8];
    mp_arg_parse_all(n_args, pos, kw, 8, allowed, a);
    mp_obj_t fns[4];
    for (int i = 0; i < 4; i++) {
        fns[i] = a[3 + i].u_obj == MP_OBJ_NULL ? mp_const_none : a[3 + i].u_obj;
    }
    space_handler(a[0].u_obj, a[1].u_obj == MP_OBJ_NULL ? mp_const_none : a[1].u_obj,
        a[2].u_obj == MP_OBJ_NULL ? mp_const_none : a[2].u_obj, fns, a[7].u_obj == MP_OBJ_NULL ? mp_const_none : a[7].u_obj);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_KW(space_on_collision_obj, 1, space_on_collision);

static mp_obj_t space_add_collision_handler(size_t n_args, const mp_obj_t *args) {
    mp_obj_t fns[4] = {mp_const_none, mp_const_none, mp_const_none, mp_const_none};
    PM_ALLOC_CHECK();
    pm_handler_t *h = mp_obj_malloc(pm_handler_t, PM_TYPE_REF(pm_handler_type));
    h->slots = space_handler(args[0], n_args > 1 ? args[1] : mp_const_none, n_args > 2 ? args[2] : mp_const_none,
        fns, mp_const_none);
    return MP_OBJ_FROM_PTR(h);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(space_add_collision_handler_obj, 1, 3, space_add_collision_handler);

static mp_obj_t space_reindex_static(mp_obj_t self_in) {
    cpSpace *sp = space_of(self_in);
    check_unlocked(sp);
    cpSpaceReindexStatic(sp);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(space_reindex_static_obj, space_reindex_static);

static void space_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    if (attr == MP_QSTR___del__ && dest[0] == MP_OBJ_NULL) {
        // GC also looks up the finaliser on a partially constructed Space.
        dest[1] = MP_OBJ_SENTINEL;
        return;
    }
    pm_space_t *o = MP_OBJ_TO_PTR(self_in);
    cpSpace *sp = space_of(self_in);
    bool load = dest[0] == MP_OBJ_NULL;
    mp_obj_t v = dest[1];
    #define SS_F(name, get, set) \
    if (attr == name) { \
        if (load) { dest[0] = PF(get(sp)); } else { set(sp, get_f(v)); dest[0] = MP_OBJ_NULL; } \
        return; }
    SS_F(MP_QSTR_damping, cpSpaceGetDamping, cpSpaceSetDamping)
    SS_F(MP_QSTR_idle_speed_threshold, cpSpaceGetIdleSpeedThreshold, cpSpaceSetIdleSpeedThreshold)
    if (attr == MP_QSTR_sleep_time_threshold) {
        if (load) {
            dest[0] = PF(cpSpaceGetSleepTimeThreshold(sp));
        } else {
            cpFloat threshold = get_f(v);
            if (sp->stepping && sp->sleepTimeThreshold >= INFINITY && !(threshold >= INFINITY)) {
                cpSpacePrepareTransitions(sp, 0, 0);
            }
            cpSpaceSetSleepTimeThreshold(sp, threshold);
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    SS_F(MP_QSTR_collision_slop, cpSpaceGetCollisionSlop, cpSpaceSetCollisionSlop)
    SS_F(MP_QSTR_collision_bias, cpSpaceGetCollisionBias, cpSpaceSetCollisionBias)
    if (attr == MP_QSTR_gravity) {
        if (load) {
            dest[0] = new_vec(cpSpaceGetGravity(sp));
        } else {
            cpSpaceSetGravity(sp, get_vec(v));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_iterations) {
        if (load) {
            dest[0] = MP_OBJ_NEW_SMALL_INT(cpSpaceGetIterations(sp));
        } else {
            mp_int_t n = mp_obj_get_int(v);
            if (n < 1) {
                mp_raise_ValueError(MP_ERROR_TEXT("iterations is at least 1"));
            }
            cpSpaceSetIterations(sp, (int)n);
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (attr == MP_QSTR_collision_persistence) {
        if (load) {
            dest[0] = mp_obj_new_int_from_uint(cpSpaceGetCollisionPersistence(sp));
        } else {
            cpSpaceSetCollisionPersistence(sp, (cpTimestamp)mp_obj_get_int_truncated(v));
            dest[0] = MP_OBJ_NULL;
        }
        return;
    }
    if (!load) {
        return;
    }
    if (attr == MP_QSTR_bodies || attr == MP_QSTR_shapes || attr == MP_QSTR_constraints) {
        mp_obj_list_t *l = MP_OBJ_TO_PTR(attr == MP_QSTR_bodies ? o->bodies : attr == MP_QSTR_shapes ? o->shapes :
            o->constraints);
        dest[0] = mp_obj_new_list(l->len, l->items);
    } else if (attr == MP_QSTR_static_body) {
        if (o->static_body == mp_const_none) {
            pm_body_t *b = body_alloc(PM_TYPE_REF(pm_body_type));
            b->b = cpSpaceGetStaticBody(sp);
            b->owned = false;
            b->space = self_in;
            cpBodySetUserData(b->b, b);
            o->static_body = MP_OBJ_FROM_PTR(b);
        }
        dest[0] = o->static_body;
    } else if (attr == MP_QSTR_current_time_step) {
        dest[0] = PF(cpSpaceGetCurrentTimeStep(sp));
    } else {
        dest[1] = MP_OBJ_SENTINEL;
    }
    #undef SS_F
}

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t space_locals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_add), MP_ROM_PTR(&space_add_obj)},
    {MP_ROM_QSTR(MP_QSTR_remove), MP_ROM_PTR(&space_remove_obj)},
    {MP_ROM_QSTR(MP_QSTR_step), MP_ROM_PTR(&space_step_obj)},
    {MP_ROM_QSTR(MP_QSTR_point_query_nearest), MP_ROM_PTR(&space_point_query_nearest_obj)},
    {MP_ROM_QSTR(MP_QSTR_segment_query_first), MP_ROM_PTR(&space_segment_query_first_obj)},
    {MP_ROM_QSTR(MP_QSTR_on_collision), MP_ROM_PTR(&space_on_collision_obj)},
    {MP_ROM_QSTR(MP_QSTR_add_collision_handler), MP_ROM_PTR(&space_add_collision_handler_obj)},
    {MP_ROM_QSTR(MP_QSTR_reindex_static), MP_ROM_PTR(&space_reindex_static_obj)},
    {MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&space_del_obj)},
};
static MP_DEFINE_CONST_DICT(space_locals, space_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    pm_space_type, MP_QSTR_Space, MP_TYPE_FLAG_NONE,
    make_new, space_make_new,
    attr, space_attr,
    locals_dict, &space_locals);
#endif

// --- Moments ------------------------------------------------------------------

static mp_obj_t mod_moment_for_circle(size_t n_args, const mp_obj_t *pos, mp_map_t *kw) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_mass, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_inner_radius, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_outer_radius, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_offset, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[4];
    mp_arg_parse_all(n_args, pos, kw, 4, allowed, a);
    return PF(cpMomentForCircle(get_f(a[0].u_obj), get_f(a[1].u_obj), get_f(a[2].u_obj), opt_vec(a[3].u_obj)));
}
static MP_DEFINE_CONST_FUN_OBJ_KW(mod_moment_for_circle_obj, 3, mod_moment_for_circle);

static mp_obj_t mod_moment_for_segment(size_t n_args, const mp_obj_t *pos, mp_map_t *kw) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_mass, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_a, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_b, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_radius, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[4];
    mp_arg_parse_all(n_args, pos, kw, 4, allowed, a);
    return PF(cpMomentForSegment(get_f(a[0].u_obj), get_vec(a[1].u_obj), get_vec(a[2].u_obj),
        a[3].u_obj == MP_OBJ_NULL ? 0 : get_f(a[3].u_obj)));
}
static MP_DEFINE_CONST_FUN_OBJ_KW(mod_moment_for_segment_obj, 3, mod_moment_for_segment);

static mp_obj_t mod_moment_for_box(mp_obj_t mass, mp_obj_t size) {
    cpVect s = get_vec(size);
    return PF(cpMomentForBox(get_f(mass), s.x, s.y));
}
static MP_DEFINE_CONST_FUN_OBJ_2(mod_moment_for_box_obj, mod_moment_for_box);

static mp_obj_t mod_moment_for_poly(size_t n_args, const mp_obj_t *pos, mp_map_t *kw) {
    PM_ARG_TABLE mp_arg_t allowed[] = {
        {MP_QSTR_mass, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_vertices, MP_ARG_REQUIRED | MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_offset, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
        {MP_QSTR_radius, MP_ARG_OBJ, {.u_obj = MP_OBJ_NULL}},
    };
    mp_arg_val_t a[4];
    mp_arg_parse_all(n_args, pos, kw, 4, allowed, a);
    size_t n;
    cpVect *v = get_verts(a[1].u_obj, &n);
    cpFloat m = cpMomentForPoly(get_f(a[0].u_obj), (int)n, v, opt_vec(a[2].u_obj),
        a[3].u_obj == MP_OBJ_NULL ? 0 : get_f(a[3].u_obj));
    m_del(cpVect, v, n);
    return PF(m);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(mod_moment_for_poly_obj, 2, mod_moment_for_poly);

// --- Module -------------------------------------------------------------------

#if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
static const MP_DEFINE_STR_OBJ(pm_revision_obj, PYMUNK_REVISION);
static const MP_DEFINE_STR_OBJ(pm_chipmunk_version_obj, "7.0.3");

static const mp_rom_map_elem_t pm_module_globals_table[] = {
    #ifdef PYMUNK_FAULT_INJECT
    {MP_ROM_QSTR(MP_QSTR__fail_after), MP_ROM_PTR(&fault_after_obj)},
    #if !defined(MICROPY_ENABLE_DYNRUNTIME) || !MICROPY_ENABLE_DYNRUNTIME
    {MP_ROM_QSTR(MP_QSTR__native_allocations), MP_ROM_PTR(&fault_native_allocations_obj)},
    #endif
    #endif
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_pymunk)},
    {MP_ROM_QSTR(MP_QSTR___revision__), MP_ROM_PTR(&pm_revision_obj)},
    {MP_ROM_QSTR(MP_QSTR_chipmunk_version), MP_ROM_PTR(&pm_chipmunk_version_obj)},
    {MP_ROM_QSTR(MP_QSTR_Vec2d), MP_ROM_PTR(&pm_vec_type)},
    {MP_ROM_QSTR(MP_QSTR_ShapeFilter), MP_ROM_PTR(&pm_filter_type)},
    {MP_ROM_QSTR(MP_QSTR_Body), MP_ROM_PTR(&pm_body_type)},
    {MP_ROM_QSTR(MP_QSTR_Shape), MP_ROM_PTR(&pm_shape_type)},
    {MP_ROM_QSTR(MP_QSTR_Circle), MP_ROM_PTR(&pm_circle_type)},
    {MP_ROM_QSTR(MP_QSTR_Segment), MP_ROM_PTR(&pm_segment_type)},
    {MP_ROM_QSTR(MP_QSTR_Poly), MP_ROM_PTR(&pm_poly_type)},
    {MP_ROM_QSTR(MP_QSTR_Constraint), MP_ROM_PTR(&pm_cons_type)},
    {MP_ROM_QSTR(MP_QSTR_PinJoint), MP_ROM_PTR(&pm_pin_type)},
    {MP_ROM_QSTR(MP_QSTR_SlideJoint), MP_ROM_PTR(&pm_slide_type)},
    {MP_ROM_QSTR(MP_QSTR_PivotJoint), MP_ROM_PTR(&pm_pivot_type)},
    {MP_ROM_QSTR(MP_QSTR_DampedSpring), MP_ROM_PTR(&pm_spring_type)},
    {MP_ROM_QSTR(MP_QSTR_SimpleMotor), MP_ROM_PTR(&pm_motor_type)},
    {MP_ROM_QSTR(MP_QSTR_Space), MP_ROM_PTR(&pm_space_type)},
    {MP_ROM_QSTR(MP_QSTR_Arbiter), MP_ROM_PTR(&pm_arb_type)},
    {MP_ROM_QSTR(MP_QSTR_moment_for_circle), MP_ROM_PTR(&mod_moment_for_circle_obj)},
    {MP_ROM_QSTR(MP_QSTR_moment_for_segment), MP_ROM_PTR(&mod_moment_for_segment_obj)},
    {MP_ROM_QSTR(MP_QSTR_moment_for_box), MP_ROM_PTR(&mod_moment_for_box_obj)},
    {MP_ROM_QSTR(MP_QSTR_moment_for_poly), MP_ROM_PTR(&mod_moment_for_poly_obj)},
};
static MP_DEFINE_CONST_DICT(pm_module_globals, pm_module_globals_table);

const mp_obj_module_t pymunk_user_cmodule = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&pm_module_globals,
};

MP_REGISTER_MODULE(MP_QSTR_pymunk, pymunk_user_cmodule);
#endif
