# Build jpegio as a native .mpy: make MPY_DIR=<micropython checkout> ARCH=x64
# SPDX-License-Identifier: MIT

MPY_DIR ?= ../../../micropython
ARCH ?= x64
MOD = jpegio
SRC = jpegio_natmod.c tjpgd.c jpegenc.c jpegio_hw.c
vpath jpegio_hw.c ../src
vpath tjpgd.c ../third_party/tjpgd
vpath jpegenc.c ../third_party/jpegenc

NATMOD_DIR ?= ../../../natmod
NATMOD_BINDINGS = ../src/jpegio.c ../src/jpegio_enc_type.h
NATMOD_BINDING_OBJ = jpegio_natmod.o
NATMOD_LIBM = 1
ifeq ($(ARCH),rv32imc)
MICROPY_FLOAT_IMPL = float
endif

JPEGIO_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
# module_api.h comes from the natmod kit's natmod/include.
MODULE_API_DIR ?= ../../.micropython-natmod/natmod/include
CFLAGS += -I../src -I$(MODULE_API_DIR) -I../third_party/tjpgd -I../third_party/jpegenc
CFLAGS += -DJPEGIO_REVISION='"$(JPEGIO_REVISION)"'
CFLAGS += -Wno-unused-function -Wno-sign-compare

include $(NATMOD_DIR)/natmod.mk

# jpegio_natmod.c includes jpegio_enc.c, whose qstrs the scan has to see too.
# It stays out of NATMOD_BINDINGS: the generated init reads the encoder's
# table from jpegio_enc_type.h.
$(CONFIG_H): ../src/jpegio_enc.c
