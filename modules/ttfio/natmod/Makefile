# Build ttfio as a native .mpy: make MPY_DIR=<micropython checkout> ARCH=x64
# SPDX-License-Identifier: MIT

MPY_DIR ?= ../../../micropython
ARCH ?= x64
MOD = ttfio
SRC = ttfio_natmod.c ttfio_core.c
vpath ttfio_core.c ../src

NATMOD_DIR ?= ../../../natmod
NATMOD_BINDINGS = ../src/mod_ttfio.c
NATMOD_BINDING_OBJ = ttfio_natmod.o
NATMOD_LIBM = 1
ifeq ($(ARCH),rv32imc)
MICROPY_FLOAT_IMPL = float
endif

TTFIO_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS += -I../src -I../third_party/stb_truetype -DTTFIO_REVISION='"$(TTFIO_REVISION)"'
CFLAGS += -Wno-unused-function -Wno-sign-compare

include $(NATMOD_DIR)/natmod.mk
