# Build gifio as a native .mpy: make MPY_DIR=<micropython checkout> ARCH=x64
# SPDX-License-Identifier: MIT

MPY_DIR ?= ../../../micropython
ARCH ?= x64
MOD = gifio
SRC = gifio_natmod.c gifio_core.c gif.c
vpath gifio_core.c ../src
vpath gif.c ../third_party/animatedgif

NATMOD_DIR ?= ../../../natmod
NATMOD_CONFIG =
NATMOD_BINDINGS = ../src/mod_gifio.c
NATMOD_BINDING_OBJ = gifio_natmod.o

GIFIO_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS += -I../src -I../third_party/animatedgif -DGIFIO_REVISION='"$(GIFIO_REVISION)"'
CFLAGS += -Wno-unused-function -Wno-sign-compare

include $(NATMOD_DIR)/natmod.mk
