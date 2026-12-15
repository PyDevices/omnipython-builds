# Build pngio as a native .mpy: make MPY_DIR=<micropython checkout> ARCH=x64
# SPDX-License-Identifier: MIT

MPY_DIR ?= ../../../micropython
ARCH ?= x64
MOD = pngio
SRC = pngio_natmod.c pngio_core.c
vpath pngio_core.c ../src

NATMOD_DIR ?= ../../../natmod
NATMOD_CONFIG = pngio_config.h
NATMOD_BINDINGS = ../src/mod_pngio.c
NATMOD_BINDING_OBJ = pngio_natmod.o

PNGIO_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS += -I../src -DPNGIO_REVISION='"$(PNGIO_REVISION)"'
CFLAGS += -Wno-unused-function -Wno-sign-compare

include $(NATMOD_DIR)/natmod.mk
