# Build pymunk as a native .mpy.
# SPDX-License-Identifier: MIT

ARCH ?= x64
MOD = pymunk
CHIPMUNK = ../vendor/chipmunk
CHIPMUNK_SRC = $(notdir $(wildcard $(CHIPMUNK)/src/*.c))
SRC = pymunk_natmod.c $(CHIPMUNK_SRC)
vpath %.c $(CHIPMUNK)/src

NATMOD_DIR ?= ../../../natmod
NATMOD_BINDINGS = ../src/mod_pymunk.c
NATMOD_BINDING_OBJ = pymunk_natmod.o
NATMOD_GLOBALS = pm_module_globals_table
NATMOD_LIBM = 1
NATMOD_CONFIG = pymunk_config.h
ifeq ($(ARCH),rv32imc)
MICROPY_FLOAT_IMPL = float
endif

PYMUNK_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
# Small pools can grow on a fragmented MicroPython heap.
CFLAGS += -isystem $(CHIPMUNK)/include -DCP_USE_DOUBLES=0 -DCP_BUFFER_BYTES=1024 -DPYMUNK_REVISION='"$(PYMUNK_REVISION)"'
ifeq ($(PYMUNK_FAULT_INJECT),1)
CFLAGS += -DPYMUNK_FAULT_INJECT=1
# Keep fault-injection objects apart from a normal build of the same ARCH.
BUILD ?= build-fault-$(ARCH)
endif
CFLAGS += -DNDEBUG -Wno-unused-function -Wno-sign-compare -fno-math-errno -fno-builtin-sinf -fno-builtin-cosf

include $(NATMOD_DIR)/natmod.mk

# Refresh the shared output from the selected build directory, even when
# switching back to an architecture whose linked file is already current.
.PHONY: $(MOD).mpy

$(addprefix $(BUILD)/,$(SRC:.c=.o)): $(wildcard $(CHIPMUNK)/include/chipmunk/*.h)
$(addprefix $(BUILD)/,$(SRC:.c=.o)): ../src/pymunk_alloc.h
$(addprefix $(BUILD)/,$(CHIPMUNK_SRC:.c=.o)): CFLAGS += -include ../src/pymunk_alloc.h
