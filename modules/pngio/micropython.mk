# pngio: PNG encode and decode. Platform-neutral C on every port.
PNGIO_MOD_DIR := $(USERMOD_DIR)
PNGIO_DIR := $(PNGIO_MOD_DIR)/src

CFLAGS_USERMOD += -I$(PNGIO_DIR)

# Which pngio this firmware was built from: pngio.__revision__.
PNGIO_REVISION := $(shell git -C $(USERMOD_DIR) describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS_USERMOD += -DPNGIO_REVISION='"$(PNGIO_REVISION)"'

SRC_USERMOD_C += $(PNGIO_DIR)/mod_pngio.c

# The engine has no qstrs, so it stays out of the QSTR scan.
SRC_USERMOD_LIB_C += $(PNGIO_DIR)/pngio_core.c

# LVGL is in this build if USER_C_MODULES names omnipython-lvgl's
# ports/micropython: a module directory whose repository root, two levels up,
# holds the generated binding. Override with PNGIO_LVGL=0/1 on the make
# command line. CircuitPython's LVGL keeps LodePNG.
ifeq ($(wildcard $(TOP)/py/circuitpy_mpconfig.h),)
PNGIO_LVMP_DIR := $(firstword $(foreach d,$(USER_C_MODULES:/=),$(if $(wildcard $(d)/../../generated/lvgl_micropython.c),$(d))))
endif
PNGIO_LVGL ?= $(if $(PNGIO_LVMP_DIR),1,0)

ifeq ($(PNGIO_LVGL),1)
# CFLAGS_USERMOD folds into CFLAGS after every module's micropython.mk is read,
# so LVGL's own objects see LV_USE_LODEPNG=0 whatever order modules were named.
CFLAGS_USERMOD += -DPNGIO_LVGL_DECODER=1 -DLV_USE_LODEPNG=0
SRC_USERMOD_LIB_C += $(PNGIO_DIR)/lvgl_decoder.c
$(eval $(BUILD)/$(patsubst $(PNGIO_MOD_DIR)/%,$(notdir $(PNGIO_MOD_DIR))/%,$(PNGIO_DIR)/lvgl_decoder.o): CFLAGS += -Wno-double-promotion -Wno-float-conversion)
endif
