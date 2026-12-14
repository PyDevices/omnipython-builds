# stm32 CMake glue — portable spibus/i2cbus and rgbmatrix, from common.

add_library(displayif_stm32 INTERFACE)
target_include_directories(displayif_stm32 INTERFACE
    ${DISPLAYIF_MOD_DIR}/src/ports/stm32
)
target_link_libraries(usermod INTERFACE displayif_stm32)
