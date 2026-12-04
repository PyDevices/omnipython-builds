# LilyGO T-Display-S3 (ESP32-S3, 16 MB flash, 8 MB octal PSRAM) with one large
# app partition. The rest is CircuitPython's own lilygo_tdisplay_s3 board,
# copied, with one change in board.c: the display is made with auto-refresh off,
# because with it on the board never shows up on USB. pins.c and mpconfigboard.h
# are unchanged.
#
# CircuitPython's 16 MB layout has two 2 MB OTA slots and a UF2 bootloader.
# With LVGL (about 1 MB), audiodsp, pygraphics and the frozen audioinstruments
# and audioeffects (about 1.2 MB), the firmware no longer fits 2 MB, so this
# layout has one 6 MB app partition and a 10 MB CIRCUITPY instead, and no UF2 bootloader: flash it with esptool. Over-the-air
# updates need two slots, so this board has none.
USB_VID = 0x303a
USB_PID = 0x813F
USB_PRODUCT = "T-Display S3"
USB_MANUFACTURER = "LILYGO"

IDF_TARGET = esp32s3

CIRCUITPY_ESP_FLASH_SIZE = 16MB
CIRCUITPY_ESP_FLASH_MODE = qio
CIRCUITPY_ESP_FLASH_FREQ = 80m

CIRCUITPY_ESP_PSRAM_SIZE = 8MB
CIRCUITPY_ESP_PSRAM_MODE = opi
CIRCUITPY_ESP_PSRAM_FREQ = 80m

# Making a SoundFont drum kit with the frozen audioinstruments takes about
# 1.7 KB of CircuitPython's default 2 KB Python call stack (pystack), so an app
# that makes one a few calls down runs out. 8 KB leaves room, out of PSRAM.
CFLAGS += -DCIRCUITPY_PYSTACK_SIZE=8192

UF2_BOOTLOADER = 0
FLASH_SIZE_SDKCONFIG = boards/$(BOARD)/sdkconfig-flash.defaults
# Neither CIRCUITPY nor an update can use a second app slot that isn't there.
CIRCUITPY_STORAGE_EXTEND = 0
CIRCUITPY_DUALBANK = 0

# LVGL links its own AnimatedGIF decoder (omnipython-lvgl's ports/circuitpython/micropython.mk).
CIRCUITPY_GIFIO = 0
