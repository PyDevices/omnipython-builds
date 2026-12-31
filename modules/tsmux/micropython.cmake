# tsmux CMake glue (see micropython.mk).
# --- which tsmux this firmware was built from ---------------------------
# Computed at build time from this repo's own git, never stored; "unknown" when
# there is no git (a tarball). Read on a target as <module>.__revision__.
execute_process(
    COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
    OUTPUT_VARIABLE TSMUX_REVISION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET)
if(NOT TSMUX_REVISION)
    set(TSMUX_REVISION "unknown")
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

add_library(usermod_tsmux INTERFACE)
target_compile_definitions(usermod_tsmux INTERFACE TSMUX_REVISION=\"${TSMUX_REVISION}\")
target_sources(usermod_tsmux INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/src/mod_tsmux.c
    ${CMAKE_CURRENT_LIST_DIR}/src/tsmux_core.c
)
target_include_directories(usermod_tsmux INTERFACE
    ${MODULE_API_DIR}
    ${CMAKE_CURRENT_LIST_DIR}/src
)
target_link_libraries(usermod INTERFACE usermod_tsmux)
