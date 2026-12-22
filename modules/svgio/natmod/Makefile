# Build svgio as a native .mpy: make MPY_DIR=<micropython checkout> ARCH=x64
# SPDX-License-Identifier: MIT

MPY_DIR ?= ../../../micropython
ARCH ?= x64
MOD = svgio
SRC = svgio_natmod.c svgio_nanosvg.c svgio_compact.c
vpath svgio_nanosvg.c ../src
vpath svgio_compact.c ../src

NATMOD_DIR ?= ../../../natmod
NATMOD_BINDINGS = ../src/mod_svgio.c
NATMOD_BINDING_OBJ = svgio_natmod.o
NATMOD_LIBM = 1
ifeq ($(ARCH),rv32imc)
MICROPY_FLOAT_IMPL = float
endif

SVGIO_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS += -I../src -I../third_party/nanosvg -DSVGIO_REVISION='"$(SVGIO_REVISION)"' -DSVGIO_LVGL_DECODER=0
CFLAGS += -Wno-unused-function -Wno-sign-compare

include $(NATMOD_DIR)/natmod.mk

$(BUILD)/svgio_compact.o: CFLAGS += -Wno-float-equal
