# ESP32 CMake glue.

add_library(displayif_esp32 INTERFACE)
target_include_directories(displayif_esp32 INTERFACE ${DISPLAYIF_MOD_DIR}/src/ports/esp32)
target_compile_options(displayif_esp32 INTERFACE -Wno-unused-function)
target_link_libraries(usermod INTERFACE displayif_esp32)

# Each module compiles to nothing on a chip without its hardware (the #if on
# soc_caps.h in each file), so importing it there raises ImportError.
target_sources(displayif_esp32 INTERFACE
    ${DISPLAYIF_MOD_DIR}/src/ports/esp32/mod_dotclockframebuffer.c
    ${DISPLAYIF_MOD_DIR}/src/ports/esp32/mod_mipidsi.c
    ${DISPLAYIF_MOD_DIR}/src/ports/esp32/mod_i80bus.c
    ${DISPLAYIF_MOD_DIR}/src/ports/esp32/mod_qspibus.c
    ${DISPLAYIF_MOD_DIR}/src/ports/esp32/mod_spibus.c
)

# esp_lcd for RGB, I80, MIPI DSI, QSPI and the SPI bus (panel IO SPI), which
# every ESP32 target has.
target_link_libraries(displayif_esp32 INTERFACE idf::esp_lcd)

if(CONFIG_IDF_TARGET_ESP32S3)
    target_compile_definitions(displayif_esp32 INTERFACE ESP_PLATFORM=1)
    target_sources(displayif_esp32 INTERFACE
        ${DISPLAYIF_MOD_DIR}/src/ports/esp32/rgbmatrix_pm.c
    )
endif()
