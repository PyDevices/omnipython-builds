# samd CMake glue.

add_library(displayif_samd INTERFACE)
target_include_directories(displayif_samd INTERFACE
    ${DISPLAYIF_MOD_DIR}/src/ports/samd
    ${DISPLAYIF_MOD_DIR}/src/include
)
target_link_libraries(usermod INTERFACE displayif_samd)

target_sources(displayif_samd INTERFACE
    ${DISPLAYIF_MOD_DIR}/src/ports/common/i80bus/gpio_bitbang.c
)

if(MCU_SERIES MATCHES "SAMD51")
    target_sources(displayif_samd INTERFACE
        ${DISPLAYIF_MOD_DIR}/src/ports/samd/mod_i80bus.c
        ${DISPLAYIF_MOD_DIR}/src/ports/samd/rgbmatrix_pm.c
        ${DISPLAYIF_MOD_DIR}/src/ports/samd/samd_irq_hook.c
    )
    target_compile_definitions(displayif_samd INTERFACE
        __SAMD51__=1
    )
endif()
