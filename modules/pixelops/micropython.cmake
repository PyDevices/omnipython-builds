# pixelops CMake glue (see micropython.mk). On an esp32p4 target the PPA is built
# in (PPA_HW=1, esp_driver_ppa, which main does not require on its own);
# everywhere else the software path does srm and convert, and fill and blend
# say there is no PPA.
# --- which pixelops this firmware was built from ---------------------------
# Computed at build time from this repo's own git, never stored; "unknown" when
# there is no git (a tarball). Read on a target as <module>.__revision__.
execute_process(
    COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
    OUTPUT_VARIABLE PPA_REVISION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET)
if(NOT PPA_REVISION)
    set(PPA_REVISION "unknown")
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

add_library(usermod_ppa INTERFACE)
target_compile_definitions(usermod_ppa INTERFACE PPA_REVISION=\"${PPA_REVISION}\")
target_sources(usermod_ppa INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/src/mod_pixelops.c
    ${CMAKE_CURRENT_LIST_DIR}/src/ppa_sw.c
    ${CMAKE_CURRENT_LIST_DIR}/src/ppa_hw.c
)
target_include_directories(usermod_ppa INTERFACE
    ${MODULE_API_DIR}
    ${CMAKE_CURRENT_LIST_DIR}/src
)
if(ESP_PLATFORM AND IDF_TARGET STREQUAL "esp32p4")
    target_compile_definitions(usermod_ppa INTERFACE PPA_HW=1)
    target_link_libraries(usermod_ppa INTERFACE idf::esp_driver_ppa idf::esp_mm)
endif()
target_link_libraries(usermod INTERFACE usermod_ppa)
