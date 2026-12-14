# MCU-shared sources — included only when building an MCU port (see root micropython.mk).

CFLAGS_USERMOD += -I$(DISPLAYIF_MOD_DIR)/src/include -I$(DISPLAYIF_MOD_DIR)/src/ports/common -Wno-unused-function

SRC_USERMOD_C += \
    $(DISPLAYIF_MOD_DIR)/src/ports/common/mp_helpers.c \
    $(DISPLAYIF_MOD_DIR)/src/ports/common/spi/mod_spibus.c \
    $(DISPLAYIF_MOD_DIR)/src/ports/common/i2c/mod_i2cbus.c \
    $(DISPLAYIF_MOD_DIR)/src/ports/common/rgbmatrix/mod_rgbmatrix.c

ifeq ($(DISPLAYIF_RGBMATRIX_USE_PROTOMATTER),1)
CFLAGS_USERMOD += -I$(DISPLAYIF_MOD_DIR)/third_party/protomatter -DDISPLAYIF_RGBMATRIX_USE_PROTOMATTER=1
# CIRCUITPY is scoped inside protomatter_mp.c — do not set it CFLAGS-wide.
SRC_USERMOD_C += $(DISPLAYIF_MOD_DIR)/src/ports/common/rgbmatrix/protomatter_mp.c
endif
