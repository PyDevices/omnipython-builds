# SPDX-License-Identifier: MIT

ARCH ?= x64
MOD = qrio
SRC = qrio_natmod.c qrio_core.c qrio_quirc.c
vpath qrio_core.c ../src
vpath qrio_quirc.c ../src

NATMOD_DIR ?= ../../../natmod
NATMOD_BINDINGS = ../src/mod_qrio.c
NATMOD_BINDING_OBJ = qrio_natmod.o
NATMOD_LIBM = 1
ifeq ($(ARCH),x64)
# The kit's x64 archive uses double-precision libm plus single-precision shims.
SRC += nearbyintf.c
vpath nearbyintf.c $(MPY_DIR)/lib/libm
endif
ifeq ($(ARCH),rv32imc)
MICROPY_FLOAT_IMPL = float
endif

QRIO_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS += -I../src -DQRIO_REVISION='"$(QRIO_REVISION)"'
CFLAGS += -Wno-sign-compare

include $(NATMOD_DIR)/natmod.mk
