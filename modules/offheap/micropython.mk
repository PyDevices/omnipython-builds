# offheap on the make ports. On MicroPython those are unix, windows and
# webassembly, where the bytes come from C's malloc; esp32 builds it through
# micropython.cmake. CircuitPython builds every port with make, so there it is
# espressif, whose bytes come from PSRAM through heap_caps as on MicroPython's
# esp32, and unix and windows. The other ports (rp2, stm32, mimxrt, samd, nrf,
# and CircuitPython's raspberrypi, atmel-samd and the rest) give their RAM to
# the GC heap, so nothing is built there and `import offheap` raises ImportError.
OFFHEAP_DIR := $(USERMOD_DIR)/src
OFFHEAP_PORT_DIR := $(abspath $(CURDIR))

ifeq ($(wildcard $(TOP)/py/circuitpy_mpconfig.h),)
OFFHEAP_PORTS := unix windows webassembly
else
OFFHEAP_PORTS := espressif unix windows
endif

ifneq ($(strip $(foreach p,$(OFFHEAP_PORTS),$(findstring /ports/$(p),$(OFFHEAP_PORT_DIR)))),)

# Which offheap this firmware was built from: offheap.__revision__.
OFFHEAP_REVISION := $(shell git -C $(USERMOD_DIR) describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS_USERMOD += -DOFFHEAP_REVISION='"$(OFFHEAP_REVISION)"'
SRC_USERMOD_C += $(OFFHEAP_DIR)/mod_offheap.c

endif
