# Waveshare ESP32-S3-Touch-LCD-4.3: ESP32-S3 (8 MB flash, 8 MB octal PSRAM),
# an 800x480 RGB panel (ST7262) and a GT911 touch controller. CircuitPython has
# no definition for it; this is ours, and it is the LCD-7's with the 4.3's name:
# the two boards share their pin map, expander and panel.
#
# The console is the UART on GPIO43/44, which the board's CH343 bridge brings
# out on its "UART" USB-C connector, so esptool flashes it with no buttons.
# The S3's own USB goes to the second connector through a multiplexer the
# CH422G expander drives (shared with CAN); board.c sets it to USB at boot.
# The PID is the board's own, from Espressif's usb-pids allocation.
USB_VID = 0x303A
USB_PID = 0x822F
USB_PRODUCT = "ESP32-S3-Touch-LCD-4.3"
USB_MANUFACTURER = "Waveshare Electronics"

CIRCUITPY_ESP_USB_SERIAL_JTAG = 0
UF2_BOOTLOADER = 0

IDF_TARGET = esp32s3

CIRCUITPY_ESP_FLASH_MODE = qio
CIRCUITPY_ESP_FLASH_FREQ = 80m
CIRCUITPY_ESP_FLASH_SIZE = 8MB

CIRCUITPY_ESP_PSRAM_SIZE = 8MB
CIRCUITPY_ESP_PSRAM_MODE = opi
CIRCUITPY_ESP_PSRAM_FREQ = 80m

# Making a SoundFont drum kit with the frozen audioinstruments takes about
# 1.7 KB of CircuitPython's default 2 KB Python call stack (pystack), so an app
# that makes one a few calls down runs out. 8 KB leaves room, out of PSRAM.
CFLAGS += -DCIRCUITPY_PYSTACK_SIZE=8192

# One 5.5 MB app partition and a 2.4 MB CIRCUITPY, in place of the 8 MB
# layout's two 2 MB OTA slots: LVGL alone is about 1 MB, and the frozen
# audioinstruments and audioeffects about 1.2 MB more, which a drive would
# otherwise hold as files. Over-the-air updates need two slots, so this board
# has none.
FLASH_SIZE_SDKCONFIG = boards/$(BOARD)/sdkconfig-flash.defaults
# Neither CIRCUITPY nor an update can use a second app slot that isn't there.
CIRCUITPY_STORAGE_EXTEND = 0
CIRCUITPY_DUALBANK = 0

# LVGL links its own AnimatedGIF decoder (omnipython-lvgl's ports/circuitpython/micropython.mk).
CIRCUITPY_GIFIO = 0

CIRCUITPY_DOTCLOCKFRAMEBUFFER = 1
