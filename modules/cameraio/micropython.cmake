# cameraio: MIPI-CSI camera capture as a MicroPython native module.
#
# MicroPython's Makefile-based ports get nothing from micropython.mk: every
# line of this module is ESP32-P4 CSI hardware, so there is nothing a unix
# build could compile. micropython.mk is CircuitPython's route in, since
# CircuitPython builds its espressif port with make. On a CMake port without
# CSI the Python-facing functions still exist -- mod_cameraio.c guards its
# bodies -- so an application can ask `cameraio.available()` rather than
# catching ImportError.
set(CAMERAIO_MOD_DIR ${CMAKE_CURRENT_LIST_DIR})
set(CAMERAIO_SRC_DIR ${CAMERAIO_MOD_DIR}/src)

# module_api.h and module_api_head.h are the natmod kit's (natmod/include in
# PyDevices/micropython-natmod). build.py sets MODULE_API_DIR to that folder, as
# an environment variable; without it they are looked for in
# modules/.micropython-natmod.
if(NOT MODULE_API_DIR)
    if(DEFINED ENV{MODULE_API_DIR})
        set(MODULE_API_DIR $ENV{MODULE_API_DIR})
    else()
        set(MODULE_API_DIR ${CMAKE_CURRENT_LIST_DIR}/../.micropython-natmod/natmod/include)
    endif()
endif()

add_library(usermod_cameraio INTERFACE)

target_sources(usermod_cameraio INTERFACE
    ${CAMERAIO_SRC_DIR}/mod_cameraio.c
    ${CAMERAIO_SRC_DIR}/sensor_table.c
    ${CAMERAIO_SRC_DIR}/sensor_tuning.c
)

target_include_directories(usermod_cameraio INTERFACE
    ${MODULE_API_DIR}
    ${CMAKE_CURRENT_LIST_DIR}/../jpegio/src
    ${CMAKE_CURRENT_LIST_DIR}/../pixelops/src
    ${CAMERAIO_SRC_DIR}
)

# The camera and ISP drivers are on the ESP32-P4. The ESP-IDF component
# manager fetches the matching sensor and SCCB drivers before usermod runs.
if(ESP_PLATFORM AND IDF_TARGET STREQUAL "esp32p4")
    idf_build_get_property(_cameraio_components BUILD_COMPONENTS)
    if(NOT "espressif__esp_cam_sensor" IN_LIST _cameraio_components)
        message(FATAL_ERROR "cameraio: add ${CAMERAIO_MOD_DIR}/components to EXTRA_COMPONENT_DIRS.")
    endif()
    # MicroPython scans for QSTRs before the managed targets supply their
    # include directories.
    idf_component_get_property(_cameraio_sensor espressif__esp_cam_sensor COMPONENT_DIR)
    idf_component_get_property(_cameraio_sccb espressif__esp_sccb_intf COMPONENT_DIR)
    target_include_directories(usermod_cameraio INTERFACE
        ${_cameraio_sensor}/include
        ${_cameraio_sccb}/include
        ${_cameraio_sccb}/sccb_i2c/include
    )
    target_link_libraries(usermod_cameraio INTERFACE
        idf::esp_driver_cam
        idf::esp_driver_isp
        idf::esp_driver_jpeg
        idf::espressif__esp_cam_sensor
        idf::espressif__esp_sccb_intf
    )
endif()

# Note there is deliberately no `-u ov5647_detect` here.
#
# Sensor drivers register their probe in a linker section that nothing in C
# ever names, so --gc-sections would drop them -- but esp_cam_sensor's own
# CMakeLists already emits the `-u` when CONFIG_CAMERA_OV5647_AUTO_DETECT_
# MIPI_INTERFACE_SENSOR is set. Adding it here as well looked harmless and
# was not: with CONFIG_CAMERA_OV5647 unset the driver is not compiled at all,
# so the forced reference resolved to nothing, the link still succeeded, and
# the detect array was empty with `ov5647_detect` left undefined in the ELF.
# The camera then reports "no sensor answered on SCCB" -- a wiring-shaped
# error for a build-configuration cause. The sdkconfig options are what
# matter; they live in the cameraio patch.

target_link_libraries(usermod INTERFACE usermod_cameraio)

# --- which cameraio this firmware was built from ----------------------
# Computed at build time from this repo's own git, never stored; "unknown" when
# there is no git (a tarball). Read on a target as <module>.__revision__.
execute_process(
    COMMAND git -C ${CAMERAIO_MOD_DIR} describe --always --dirty --abbrev=7
    OUTPUT_VARIABLE CAMERAIO_REVISION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET)
if(NOT CAMERAIO_REVISION)
    set(CAMERAIO_REVISION "unknown")
endif()
target_compile_definitions(usermod_cameraio INTERFACE CAMERAIO_REVISION=\"${CAMERAIO_REVISION}\")
