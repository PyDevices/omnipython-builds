# Waveshare ESP32-P4-WIFI6-DEV-KIT: ESP32-P4 (revision 3, 16 MB flash, 32 MB
# PSRAM) with an ESP32-C6 for Wi-Fi 6 and Bluetooth. CircuitPython has no
# definition for it; this is ours, after CircuitPython's ESP32-P4X-Function-EV.
#
# The console is the P4's USB Serial/JTAG, on the USB-C marked "USB", so
# esptool flashes it with no buttons. Opening or closing that port resets the
# chip. The high-speed OTG port is wired as a host (the Type-A sockets), so
# there is no USB device and no CIRCUITPY drive over USB; files go over the
# REPL. The creator and creation IDs stand in until this board has registered
# ones.
CIRCUITPY_CREATOR_ID = 0x00000000
CIRCUITPY_CREATION_ID = 0x00000000

CIRCUITPY_USB_DEVICE = 0
CIRCUITPY_ESP_USB_SERIAL_JTAG = 1

IDF_TARGET = esp32p4

# Wi-Fi comes from the ESP32-C6 over ESP-Hosted on SDIO; the sdkconfig names
# its pins.
CIRCUITPY_ESP_HOSTED = 1

CIRCUITPY_ESP_FLASH_SIZE = 16MB
CIRCUITPY_ESP_FLASH_MODE = qio
CIRCUITPY_ESP_FLASH_FREQ = 80m

CIRCUITPY_ESP_PSRAM_SIZE = 32MB
CIRCUITPY_ESP_PSRAM_MODE = hpi
CIRCUITPY_ESP_PSRAM_FREQ = 200m

# Making a SoundFont drum kit with the frozen audioinstruments takes about
# 1.7 KB of CircuitPython's default 2 KB Python call stack (pystack), so an app
# that makes one a few calls down runs out. 8 KB leaves room, out of PSRAM.
CFLAGS += -DCIRCUITPY_PYSTACK_SIZE=8192

CIRCUITPY_ESP32P4_REV = 3

# One 6 MB app partition and a 10 MB CIRCUITPY, in place of the 16 MB layout's
# two 2 MB OTA slots: LVGL, audiodsp and pygraphics come to 1.9 MB, which
# leaves a 2 MB slot no room. Over-the-air updates need two slots, so this
# board has none.
FLASH_SIZE_SDKCONFIG = boards/$(BOARD)/sdkconfig-flash.defaults
CIRCUITPY_STORAGE_EXTEND = 0
CIRCUITPY_DUALBANK = 0

# LVGL links its own AnimatedGIF decoder (omnipython-lvgl's ports/circuitpython/micropython.mk).
CIRCUITPY_GIFIO = 0

# CircuitPython's own qrio reads QR codes from cameraio frames. The port turns it
# on only where its own camera is, and that is off on the P4, so turn it on here.
CIRCUITPY_QRIO = 1
