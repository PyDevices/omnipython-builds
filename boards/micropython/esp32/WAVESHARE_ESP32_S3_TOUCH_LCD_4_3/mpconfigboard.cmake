include(boards/mpconfigboard_esp32s3_common.cmake)

list(APPEND SDKCONFIG_DEFAULTS
    boards/sdkconfig.flash_qio_80m
    boards/sdkconfig.csi
    boards/sdkconfig.240mhz
    boards/sdkconfig.spiram_oct
)

# The LCD_4_3 compatibility variant gets its flash size from build.py.
if(NOT MICROPY_BOARD_VARIANT)
    list(APPEND SDKCONFIG_DEFAULTS
        ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.flash
    )
endif()

set(MICROPY_FROZEN_MANIFEST ${CMAKE_CURRENT_LIST_DIR}/manifest.py)
