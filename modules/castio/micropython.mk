# castio on Makefile-built firmware, which here means CircuitPython.
#
# MicroPython's Makefile ports get nothing from this file: castio is the
# ESP32-P4's, and MicroPython's esp32 port builds it through micropython.cmake.
# CircuitPython builds its espressif port with make, so on an ESP32-P4 castio
# is built in here. It talks to lwIP directly, under CircuitPython's own
# socketpool, and encodes and muxes through h264enc and tsmux: name all three
# (`--modules castio,h264enc,tsmux,pixelops`), or Cast() and Hls() say which is
# missing.
#
# CircuitPython's ESP32-P4 port has no network yet (it doesn't drive the
# boards' ESP32-C6 radio), so lwIP isn't in its firmware. castio is then built
# with CASTIO_NO_NETWORK: castio_nonet.c stands in for the few lwIP calls it
# makes, and start() says there is no network rather than sending nothing.
#
# On any other CircuitPython target, unix included, castio isn't built and
# there is no module to import.

ifneq ($(wildcard $(TOP)/py/circuitpy_mpconfig.h),)
ifeq ($(IDF_TARGET),esp32p4)

CASTIO_MOD_DIR := $(USERMOD_DIR)
# module_api.h and module_api_head.h are the natmod kit's (natmod/include in
# PyDevices/micropython-natmod). build.py sets MODULE_API_DIR to that folder;
# without it they are looked for in modules/.micropython-natmod.
MODULE_API_DIR ?= $(CASTIO_MOD_DIR)/../.micropython-natmod/natmod/include
CFLAGS_USERMOD += -I$(MODULE_API_DIR) -I$(CASTIO_MOD_DIR)/../tsmux/src -I$(CASTIO_MOD_DIR)/../h264enc/src -I$(CASTIO_MOD_DIR)/../audioif/src

SRC_USERMOD_C += $(CASTIO_MOD_DIR)/src/mod_castio.c $(CASTIO_MOD_DIR)/src/castio_hls.c $(CASTIO_MOD_DIR)/src/castio_rtsp.c
CFLAGS_USERMOD += -I$(CASTIO_MOD_DIR)/src

# Which castio this firmware was built from: castio.__revision__.
CASTIO_REVISION := $(shell git -C $(USERMOD_DIR) describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS_USERMOD += -DCASTIO_REVISION='"$(CASTIO_REVISION)"'

ifeq ($(CIRCUITPY_WIFI),0)
CFLAGS_USERMOD += -DCASTIO_NO_NETWORK=1
# No qstrs: it stays out of the QSTR scan.
SRC_USERMOD_LIB_C += $(CASTIO_MOD_DIR)/src/castio_nonet.c
endif

endif
endif
