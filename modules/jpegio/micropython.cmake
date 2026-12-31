# jpegio CMake glue (see micropython.mk for what the variables mean).

set(JPEGIO_DIR ${CMAKE_CURRENT_LIST_DIR}/src)
set(JPEGIO_THIRD_PARTY ${CMAKE_CURRENT_LIST_DIR}/third_party)

# --- which jpegio this firmware was built from ---------------------------
# Computed at build time from this repo's own git, never stored; "unknown" when
# there is no git (a tarball). Read on a target as <module>.__revision__.
execute_process(
    COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
    OUTPUT_VARIABLE JPEGIO_REVISION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET)
if(NOT JPEGIO_REVISION)
    set(JPEGIO_REVISION "unknown")
endif()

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

add_library(usermod_jpegio INTERFACE)
target_compile_definitions(usermod_jpegio INTERFACE JPEGIO_REVISION=\"${JPEGIO_REVISION}\")
target_include_directories(usermod_jpegio INTERFACE
    ${MODULE_API_DIR}
    ${JPEGIO_THIRD_PARTY}/tjpgd
    ${JPEGIO_THIRD_PARTY}/jpegenc
)
target_link_libraries(usermod INTERFACE usermod_jpegio)

# The vendored TJpgDec is the firmware's only one (LVGL's is off by config).
# jpegenc/ is the software encoder every port gets; jpegio_hw.c is the P4's
# JPEG engine, and two stubs everywhere else.
target_sources(usermod_jpegio INTERFACE
    ${JPEGIO_DIR}/jpegio.c
    ${JPEGIO_DIR}/jpegio_hw.c
    ${JPEGIO_THIRD_PARTY}/tjpgd/tjpgd.c
)

# JPEGIO_ENCODER OFF (set it in a board's or variant's CMake) builds the
# decoder alone, without JpegEncoder: about 10 KB less on an ESP32.
if(NOT DEFINED JPEGIO_ENCODER)
    set(JPEGIO_ENCODER ON)
endif()
if(JPEGIO_ENCODER)
    target_sources(usermod_jpegio INTERFACE
        ${JPEGIO_DIR}/jpegio_enc.c
        ${JPEGIO_THIRD_PARTY}/jpegenc/jpegenc.c
    )
else()
    target_compile_definitions(usermod_jpegio INTERFACE JPEGIO_ENCODER=0)
endif()

# The P4 uses its JPEG engine for encoding and its JPEG engine with the PPA
# for full-range decode to RGB565.
if(ESP_PLATFORM AND IDF_TARGET STREQUAL "esp32p4")
    target_compile_definitions(usermod_jpegio INTERFACE JPEGIO_HW=1 JPEGIO_HW_SRM=1)
    target_link_libraries(usermod_jpegio INTERFACE idf::esp_driver_jpeg idf::esp_driver_ppa)
endif()

# The LVGL image decoder (lvgl_decoder.c) is built only when LVGL is in this
# build: when USER_C_MODULES names omnipython-lvgl's ports/micropython (its
# repository root, two levels up, holds the generated binding), decided the
# way micropython.mk decides it: what is on disk beside this module says
# nothing about what this build selected, and jpegio has to build without
# LVGL. Override with -DJPEGIO_LVGL=ON/OFF. The decoder includes "lvgl/lvgl.h"
# and "lvgl/src/...", which resolve through the root that port itself puts on
# the include path, so nothing here needs to know where the checkout is.
if(NOT DEFINED JPEGIO_LVGL)
    set(JPEGIO_LVGL OFF)
    foreach(_jpegio_mod ${USER_C_MODULES})
        if(NOT IS_DIRECTORY "${_jpegio_mod}")
            get_filename_component(_jpegio_mod "${_jpegio_mod}" DIRECTORY)
        endif()
        if(EXISTS "${_jpegio_mod}/../../generated/lvgl_micropython.c")
            set(JPEGIO_LVGL ON)
        endif()
    endforeach()
endif()

if(JPEGIO_LVGL)
    target_compile_definitions(usermod_jpegio INTERFACE JPEGIO_LVGL_DECODER=1)
    # No qstrs of its own (the Python-visible names live in jpegio.c).
    target_sources(usermod_jpegio INTERFACE
        ${JPEGIO_DIR}/lvgl_decoder.c
    )
endif()
