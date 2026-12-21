# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

NATMOD_MK := $(lastword $(MAKEFILE_LIST))
NATMOD_DIR ?= $(patsubst %/,%,$(dir $(NATMOD_MK)))
NATMOD_GLOBALS ?= $(MOD)_module_globals_table

SRC += natmod_shims.c natmod_libc.c
vpath natmod_shims.c $(NATMOD_DIR)
vpath natmod_libc.c $(NATMOD_DIR)

ifneq ($(strip $(NATMOD_CONFIG)),)
CFLAGS += $(addprefix -include ,$(NATMOD_CONFIG))
endif
CFLAGS += -I$(BUILD) -include $(NATMOD_DIR)/natmod_prefix.h
CFLAGS += -ffunction-sections -fdata-sections -fno-builtin-memcmp -fno-builtin-strlen

# Cortex-M0 needs compiler helpers for operations such as division.
ifeq ($(NATMOD_LIBM),1)
LINK_RUNTIME ?= 0
else ifeq ($(ARCH),armv6m)
LINK_RUNTIME ?= 1
endif

include $(MPY_DIR)/py/dynruntime.mk

MPY_LD = $(PYTHON) $(NATMOD_DIR)/merge_link.py $(CROSS)ld $(CROSS)strip $(MPY_DIR)/tools/mpy_ld.py $(NATMOD_LINK_LIBRARIES)

ifneq ($(strip $(NATMOD_BINDINGS)),)
$(BUILD)/$(NATMOD_BINDING_OBJ): $(BUILD)/natmod_init.c
$(BUILD)/natmod_init.c: $(NATMOD_DIR)/gen_init.py $(NATMOD_BINDINGS) $(NATMOD_MK) Makefile | $(BUILD)/
	$(Q)$(PYTHON) $< --table $(NATMOD_GLOBALS) $(NATMOD_INIT_FLAGS) -o $@ $(NATMOD_BINDINGS)

$(CONFIG_H): $(NATMOD_BINDINGS) $(BUILD)/natmod_init.c
endif

# mpy_ld scans raw source for qstrs. The common headers and included bindings
# have qstrs of their own and must also be passed to the scan.
$(CONFIG_H): $(NATMOD_DIR)/natmod_prefix.h $(NATMOD_DIR)/natmod_shims.h $(NATMOD_CONFIG) $(NATMOD_MK)
$(CONFIG_H): $(NATMOD_DIR)/merge_link.py $(NATMOD_DIR)/merge.ld

ifeq ($(NATMOD_LIBM),1)
NATMOD_LINK_LIBRARIES = --merge-libraries
ifeq ($(ARCH),xtensawin)
NATMOD_LIBM_ARCHIVE := $(shell $(CC) $(CFLAGS_ARCH) -print-file-name=libm.a)
else
include $(NATMOD_DIR)/libm.mk
endif
MPY_LD_FLAGS += -l $(NATMOD_LIBM_ARCHIVE) -l $(shell $(CC) $(CFLAGS_ARCH) -print-libgcc-file-name)
endif

# Release evidence is made only from a clean build using the same flags as the
# binding. This also prevents a changed command-line configuration from leaving
# an older object or .mpy in the release.
.PHONY: natmod-evidence
natmod-evidence:
	@test -n "$(NATMOD_ASSET)" && test -n "$(NATMOD_BINDING_OBJ)" || { echo 'Set NATMOD_ASSET and NATMOD_BINDING_OBJ' >&2; exit 1; }
	$(Q)rm -f "$(NATMOD_ASSET)" "$(NATMOD_ASSET).json"
	+$(Q)$(MAKE) clean
	+$(Q)$(MAKE) all
	$(Q)$(CC) $(CFLAGS) -include $(patsubst %.o,%.c,$(NATMOD_BINDING_OBJ)) -fsyntax-only -x c $(NATMOD_DIR)/object_repr.h
	$(Q)$(CC) $(CFLAGS) -include $(patsubst %.o,%.c,$(NATMOD_BINDING_OBJ)) -E -P -x c $(NATMOD_DIR)/object_repr.h -o $(BUILD)/object_repr.i
	$(Q)$(PYTHON) $(NATMOD_DIR)/evidence.py $(MOD).mpy "$(NATMOD_ASSET)" < $(BUILD)/object_repr.i
