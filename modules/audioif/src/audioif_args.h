// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: Copyright (c) 2026 PyDevices

#pragma once

#include "py/runtime.h"

// The portable keywords come first. Give the shared driver the same defaults
// for the remaining options as an audioutility call that omits them.
static inline void audioif_parse_args(size_t n_args, size_t n_kw,
    const mp_obj_t *all_args, const mp_arg_t *allowed, mp_arg_val_t *args,
    size_t count, size_t portable_count, bool extended) {
    size_t accepted = extended ? count : portable_count;
    mp_arg_parse_all_kw_array(n_args, n_kw, all_args, accepted, allowed, args);
    for (size_t i = accepted; i < count; ++i) {
        args[i] = allowed[i].defval;
    }
}
