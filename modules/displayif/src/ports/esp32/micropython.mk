# ESP32 port — ESP-IDF LCD / RGB peripherals.
#
# Each module compiles to nothing on a chip without its hardware (the #if on
# soc_caps.h in each file), so importing it there raises ImportError.

CFLAGS_USERMOD += -I$(DISPLAYIF_MOD_DIR)/src/ports/esp32 -Wno-unused-function

SRC_USERMOD_C += \
    $(DISPLAYIF_MOD_DIR)/src/ports/esp32/mod_dotclockframebuffer.c \
    $(DISPLAYIF_MOD_DIR)/src/ports/esp32/mod_mipidsi.c \
    $(DISPLAYIF_MOD_DIR)/src/ports/esp32/mod_i80bus.c \
    $(DISPLAYIF_MOD_DIR)/src/ports/esp32/mod_qspibus.c

ifeq ($(IDF_TARGET),esp32s3)
DISPLAYIF_RGBMATRIX_USE_PROTOMATTER = 1
CFLAGS_USERMOD += -DESP_PLATFORM=1
SRC_USERMOD_C += $(DISPLAYIF_MOD_DIR)/src/ports/esp32/rgbmatrix_pm.c
endif
