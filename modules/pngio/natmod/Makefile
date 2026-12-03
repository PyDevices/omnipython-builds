# Build pngio as a native .mpy: make MPY_DIR=<micropython checkout> ARCH=x64
# SPDX-License-Identifier: MIT

MPY_DIR ?= ../../../micropython
MOD = pngio
SRC = pngio_natmod.c pngio_core.c natmod_libc.c
vpath pngio_core.c ../src
ARCH ?= x64

PNGIO_REVISION := $(shell git -C .. describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS += -include natmod_prefix.h -fno-builtin-memcmp -I../src -I$(BUILD) -DPNGIO_REVISION='"$(PNGIO_REVISION)"'
CFLAGS += -Wno-unused-function -Wno-sign-compare

# armv6m has no divide instruction, so it takes its helpers from libgcc.
ifeq ($(ARCH),armv6m)
LINK_RUNTIME = 1
endif

include $(MPY_DIR)/py/dynruntime.mk

# xtensawin links from one merged object: merge_link.py says why.
ifeq ($(ARCH),xtensawin)
MPY_LD := $(PYTHON) merge_link.py $(CROSS)ld $(MPY_DIR)/tools/mpy_ld.py
endif

$(BUILD)/pngio_natmod.o: $(BUILD)/natmod_init.c
$(BUILD)/natmod_init.c: gen_init.py ../src/mod_pngio.c | $(BUILD)
	$(Q)$(PYTHON) gen_init.py ../src/mod_pngio.c $@

# mpy_ld finds qstrs by scanning the files it's given, and the C here is
# included, not listed, so hand it every source too.
$(CONFIG_H): ../src/mod_pngio.c natmod_shims.h $(BUILD)/natmod_init.c
