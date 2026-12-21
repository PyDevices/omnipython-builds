# qrio CMake glue (see micropython.mk).
set(QRIO_DIR ${CMAKE_CURRENT_LIST_DIR}/src)

# Computed at build time from this repo's own git, never stored; "unknown" when
# there is no git (a tarball). Read on a target as qrio.__revision__.
execute_process(
    COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
    OUTPUT_VARIABLE QRIO_REVISION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET)
if(NOT QRIO_REVISION)
    set(QRIO_REVISION "unknown")
endif()

add_library(usermod_qrio INTERFACE)
target_compile_definitions(usermod_qrio INTERFACE QRIO_REVISION=\"${QRIO_REVISION}\")
target_include_directories(usermod_qrio INTERFACE ${QRIO_DIR})
target_sources(usermod_qrio INTERFACE
    ${QRIO_DIR}/mod_qrio.c
    ${QRIO_DIR}/qrio_core.c
    ${QRIO_DIR}/qrio_quirc.c
)
target_link_libraries(usermod INTERFACE usermod_qrio)
