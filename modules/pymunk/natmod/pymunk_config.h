// SPDX-License-Identifier: MIT

#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>

int pymunk_vsnprintf(char *out, size_t size, const char *fmt, va_list args);
#define vsnprintf pymunk_vsnprintf
void pymunk_abort(void) __attribute__((noreturn));
#define abort pymunk_abort
