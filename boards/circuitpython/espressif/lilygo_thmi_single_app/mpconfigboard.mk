# LilyGO T-HMI (ESP32-S3, 16 MB flash, 8 MB octal PSRAM, 2.8" ST7789 on an
# 8-bit parallel bus, XPT2046 touch). CircuitPython has no board of its own
# for it, so this is its generic ESP32-S3 DevKitC-1 board (board.c, and
# pins.c naming every GPIO) without the DevKitC's NeoPixel, which is on GPIO
# 48, the panel's D0 here. The board config in omnipython names the panel's
# and touch's pins.
#
# With LVGL (about 1 MB), audiodsp, pygraphics and the frozen audioinstruments
# and audioeffects (about 1.2 MB), the firmware is larger than the 2 MB app
# slots of CircuitPython's 16 MB layouts, so this one has one 6 MB app partition
# and a 10 MB CIRCUITPY, and no UF2 bootloader: flash it with esptool.
# Over-the-air updates need two slots, so this board has none.
USB_VID = 0x303A
USB_PID = 0x7003
USB_PRODUCT = "T-HMI"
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
