# Module settings for an OmniPython build of the GIGA Display Shield.

# ulab with numpy's array core and elementwise maths only (ulab_config.h),
# which leaves room for Bluetooth beside LVGL, audiodsp and usbhost.
CFLAGS += -DULAB_CONFIG_FILE='"ulab_config.h"'

# LVGL without its 40 px font, to make room as well. A program that wants it
# can load omnipython-lvgl's montserrat_40.bin at run time.
CFLAGS += -DLV_FONT_MONTSERRAT_40=0

# LVGL's built-in font bitmaps (LV_ATTRIBUTE_LARGE_CONST) go to the same QSPI
# region, read in place like the ROMFS. Only the main thread draws text, and
# the QSPI leaves memory-mapped mode only while that thread writes the flash
# filesystem, so nothing reads a glyph while it is away.
CFLAGS += -DLV_ATTRIBUTE_LARGE_CONST='__attribute__((section(".qspi_rodata")))'

# With nothing frozen, upstream's frozen_content.c declares the empty frozen
# .mpy table with another pointer type than py/frozenmod.c, and LTO compares
# the two. Both are an array of NULL pointers, so that stays a warning.
CFLAGS += -Wno-error=lto-type-mismatch
