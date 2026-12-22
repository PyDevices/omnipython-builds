# Build pixelops as a native .mpy: make MPY_DIR=<micropython checkout> ARCH=x64
# SPDX-License-Identifier: MIT

MPY_DIR ?= ../../../micropython
ARCH ?= x64
MOD = pixelops
SRC = pixelops_natmod.c ppa_sw.c ppa_hw.c
vpath %.c ../src

NATMOD_DIR ?= ../../../natmod
NATMOD_BINDINGS = ../src/mod_pixelops.c
NATMOD_BINDING_OBJ = pixelops_natmod.o
NATMOD_GLOBALS = ppa_module_globals_table
LINK_RUNTIME = 1
PPA_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS += -I../src -I../.. -DPPA_REVISION='"$(PPA_REVISION)"'
CFLAGS += -Wno-unused-function -Wno-sign-compare

include $(NATMOD_DIR)/natmod.mk
