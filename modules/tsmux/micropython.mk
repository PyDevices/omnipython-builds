# tsmux: portable C, built on every port. tsmux_core.c is the muxer with no
# MicroPython in it (castio links the same file on the P4); mod_tsmux.c is the
# Python binding.
TSMUX_DIR := $(USERMOD_DIR)/src
# module_api.h and module_api_head.h are the natmod kit's (natmod/include in
# PyDevices/micropython-natmod). build.py sets MODULE_API_DIR to that folder;
# without it they are looked for in modules/.micropython-natmod.
MODULE_API_DIR ?= $(TSMUX_DIR)/../../.micropython-natmod/natmod/include
CFLAGS_USERMOD += -I$(MODULE_API_DIR)

CFLAGS_USERMOD += -I$(TSMUX_DIR)

# Which tsmux this firmware was built from: tsmux.__revision__.
TSMUX_REVISION := $(shell git -C $(USERMOD_DIR) describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS_USERMOD += -DTSMUX_REVISION='"$(TSMUX_REVISION)"'

SRC_USERMOD_C += $(TSMUX_DIR)/mod_tsmux.c

# No qstrs: it stays out of the QSTR scan.
SRC_USERMOD_LIB_C += $(TSMUX_DIR)/tsmux_core.c
