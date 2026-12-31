# Build tsmux as a native .mpy: make MPY_DIR=<micropython checkout> ARCH=x64
# SPDX-License-Identifier: MIT

MPY_DIR ?= ../../../micropython
ARCH ?= x64
MOD = tsmux
SRC = tsmux_natmod.c tsmux_core.c
vpath tsmux_core.c ../src

NATMOD_DIR ?= ../../../natmod
NATMOD_BINDINGS = ../src/mod_tsmux.c
NATMOD_BINDING_OBJ = tsmux_natmod.o
TSMUX_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
# module_api.h comes from the natmod kit's natmod/include.
MODULE_API_DIR ?= ../../.micropython-natmod/natmod/include
CFLAGS += -I../src -I$(MODULE_API_DIR) -DTSMUX_REVISION='"$(TSMUX_REVISION)"'
CFLAGS += -Wno-unused-function -Wno-sign-compare

include $(NATMOD_DIR)/natmod.mk
