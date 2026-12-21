# Select repository modules with OMNIPYTHON_MODULES="pngio ttfio".
# MicroPython v1.29+ also accepts individual module directories directly.
ifeq ($(strip $(OMNIPYTHON_MODULES)),)
$(error Set OMNIPYTHON_MODULES to a space-separated list, for example "pngio ttfio")
endif

OMNIPYTHON_ROOT := $(USERMOD_DIR)
OMNIPYTHON_PORT := $(notdir $(CURDIR))
OMNIPYTHON_SUPPORTED := gifio jpegio picotts pixelops pngio qrio svgio tsmux ttfio usbhost
ifneq ($(filter unix windows webassembly,$(OMNIPYTHON_PORT)),)
OMNIPYTHON_SUPPORTED += offheap tflite
endif
ifneq ($(filter unix windows,$(OMNIPYTHON_PORT))$(filter h7,$(MCU_SERIES)),)
OMNIPYTHON_SUPPORTED += audioif
endif
ifneq ($(filter unix windows mimxrt samd stm32,$(OMNIPYTHON_PORT)),)
OMNIPYTHON_SUPPORTED += displayif
endif
ifneq ($(filter unix windows,$(OMNIPYTHON_PORT)),)
OMNIPYTHON_SUPPORTED += mdns
endif
ifeq ($(OMNIPYTHON_PORT),unix)
OMNIPYTHON_SUPPORTED += btclassic
endif

# Register each real module directory so MicroPython can derive its object
# paths and find its sources. The repository root has no sources of its own.
USERMOD_DIRS := $(filter-out $(OMNIPYTHON_ROOT),$(USERMOD_DIRS))
$(foreach module,$(sort $(OMNIPYTHON_MODULES)),\
    $(if $(filter $(OMNIPYTHON_SUPPORTED),$(module)),,\
        $(error $(module) cannot build on $(OMNIPYTHON_PORT). Choose from $(OMNIPYTHON_SUPPORTED)))\
    $(eval USERMOD_DIR := $(OMNIPYTHON_ROOT)/modules/$(module))\
    $(eval USERMOD_DIRS += $(USERMOD_DIR))\
    $(eval include $(USERMOD_DIR)/micropython.mk))
USERMOD_DIR := $(OMNIPYTHON_ROOT)
