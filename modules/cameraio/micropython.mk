# cameraio on Makefile-built firmware, which here means CircuitPython.
#
# MicroPython's Makefile ports (unix, rp2, ...) get nothing from this file:
# every line of cameraio is ESP32-P4 CSI hardware, and MicroPython's esp32 port
# builds it through micropython.cmake. CircuitPython builds every port with
# make, its espressif port included, so this is its route in:
#
#   make -C ports/espressif BOARD=<an ESP32-P4 board> USER_C_MODULES=/path/to/cameraio \
#       USER_ESP_IDF_COMPONENT_DIRS="/path/to/esp_cam_sensor /path/to/esp_sccb_intf /path/to/cmake_utilities"
#
# That needs CircuitPython's espressif port to build ESP-IDF components a
# module asks for (USER_ESP_IDF_COMPONENTS), which it doesn't on its own;
# omnipython-builds carries the patch, and its build_mp.py fetches the
# three components at their pinned versions and passes them. The board's
# sdkconfig has to enable a sensor driver and its auto-detection, for example
# CONFIG_CAMERA_OV5647=y and CONFIG_CAMERA_OV5647_AUTO_DETECT_MIPI_INTERFACE_SENSOR=y;
# without them every camera reports as absent.
#
# On any other CircuitPython target the module still builds, and
# cameraio.available() says False.

ifneq ($(wildcard $(TOP)/py/circuitpy_mpconfig.h),)

CAMERAIO_MOD_DIR := $(USERMOD_DIR)
# module_api.h and module_api_head.h are the natmod kit's (natmod/include in
# PyDevices/micropython-natmod). build.py sets MODULE_API_DIR to that folder;
# without it they are looked for in modules/.micropython-natmod.
MODULE_API_DIR ?= $(CAMERAIO_MOD_DIR)/../.micropython-natmod/natmod/include
CFLAGS_USERMOD += -I$(MODULE_API_DIR) -I$(CAMERAIO_MOD_DIR)/../jpegio/src -I$(CAMERAIO_MOD_DIR)/../pixelops/src

SRC_USERMOD_C += $(CAMERAIO_MOD_DIR)/src/mod_cameraio.c
CFLAGS_USERMOD += -I$(CAMERAIO_MOD_DIR)/src

# Which cameraio this firmware was built from: cameraio.__revision__.
CAMERAIO_REVISION := $(shell git -C $(CAMERAIO_MOD_DIR) describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS_USERMOD += -DCAMERAIO_REVISION='"$(CAMERAIO_REVISION)"'

ifeq ($(IDF_TARGET),esp32p4)
CAMERAIO_CAM_SENSOR := $(filter %/esp_cam_sensor,$(USER_ESP_IDF_COMPONENT_DIRS:/=))
CAMERAIO_SCCB := $(filter %/esp_sccb_intf,$(USER_ESP_IDF_COMPONENT_DIRS:/=))
ifeq ($(CAMERAIO_CAM_SENSOR),)
$(error cameraio: USER_ESP_IDF_COMPONENT_DIRS names no esp_cam_sensor. ESP-IDF has no camera sensor drivers; build with omnipython-builds' build_mp.py, or pass the esp_cam_sensor, esp_sccb_intf and cmake_utilities component directories)
endif
ifeq ($(CAMERAIO_SCCB),)
$(error cameraio: USER_ESP_IDF_COMPONENT_DIRS names no esp_sccb_intf, which esp_cam_sensor needs)
endif

# The CSI controller, the ISP behind it and their HAL, the sensor drivers and
# their SCCB layer: each builds a library, and the port links them.
USER_ESP_IDF_COMPONENTS += esp_driver_cam esp_driver_isp esp_hal_cam esp_cam_sensor esp_sccb_intf
# Sensors described in Python data (Camera(sensor=...)).
SRC_USERMOD_C += $(CAMERAIO_MOD_DIR)/src/sensor_table.c
# Each sensor's colour tuning, as data.
SRC_USERMOD_C += $(CAMERAIO_MOD_DIR)/src/sensor_tuning.c

# CircuitPython compiles modules outside ESP-IDF's CMake, so the components'
# include directories are named here.
CAMERAIO_IDF := $(TOP)/ports/espressif/esp-idf/components
CFLAGS_USERMOD += \
	-isystem $(CAMERAIO_IDF)/esp_driver_cam/include \
	-isystem $(CAMERAIO_IDF)/esp_driver_cam/interface \
	-isystem $(CAMERAIO_IDF)/esp_driver_cam/csi/include \
	-isystem $(CAMERAIO_IDF)/esp_driver_isp/include \
	-isystem $(CAMERAIO_IDF)/esp_hal_cam/include \
	-isystem $(CAMERAIO_IDF)/esp_hal_cam/esp32p4/include \
	-isystem $(CAMERAIO_CAM_SENSOR)/include \
	-isystem $(CAMERAIO_SCCB)/include \
	-isystem $(CAMERAIO_SCCB)/interface \
	-isystem $(CAMERAIO_SCCB)/sccb_i2c/include
endif

endif
