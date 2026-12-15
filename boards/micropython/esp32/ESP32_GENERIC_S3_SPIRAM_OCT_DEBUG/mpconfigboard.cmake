include(boards/mpconfigboard_esp32s3_common.cmake)

list(APPEND SDKCONFIG_DEFAULTS
    boards/sdkconfig.flash_qio_80m
    boards/sdkconfig.csi
)

if(NOT MICROPY_BOARD_VARIANT)
    # Stock make needs a flash coredump slot. The compatibility variant
    # gets its table from the build driver, which can resize it.
    set(SDKCONFIG_PARTITIONS ${CMAKE_CURRENT_BINARY_DIR}/sdkconfig.debug-partitions)
    file(WRITE "${SDKCONFIG_PARTITIONS}"
        "CONFIG_PARTITION_TABLE_CUSTOM=y\n"
        "CONFIG_PARTITION_TABLE_CUSTOM_FILENAME=\"${CMAKE_CURRENT_LIST_DIR}/partitions.csv\"\n"
    )
    list(APPEND SDKCONFIG_DEFAULTS ${SDKCONFIG_PARTITIONS})
endif()

set(MICROPY_FROZEN_MANIFEST ${CMAKE_CURRENT_LIST_DIR}/manifest.py)
