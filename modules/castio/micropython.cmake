# castio: the cast as a FreeRTOS task on core 0 (h264enc's PPA + H.264 encode,
# tsmux's MPEG-TS, and RTP), ESP32-P4 only. The encoding and the muxing are
# h264enc's and tsmux's, called through their C APIs by import, so a
# firmware names all three to cast (`--modules castio,h264enc,tsmux`, or
# `all`); without either, Cast() says which is missing. Every other port and
# chip skips castio whole. CircuitPython builds it through micropython.mk.
if(ESP_PLATFORM AND IDF_TARGET STREQUAL "esp32p4")
    # --- which castio this firmware was built from ---------------------------
    # Computed at build time from this repo's own git, never stored; "unknown" when
    # there is no git (a tarball). Read on a target as <module>.__revision__.
    execute_process(
        COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
        OUTPUT_VARIABLE CASTIO_REVISION
        OUTPUT_STRIP_TRAILING_WHITESPACE
        ERROR_QUIET)
    if(NOT CASTIO_REVISION)
        set(CASTIO_REVISION "unknown")
    endif()
    add_library(usermod_castio INTERFACE)
    target_compile_definitions(usermod_castio INTERFACE CASTIO_REVISION=\"${CASTIO_REVISION}\")
    target_sources(usermod_castio INTERFACE
        ${CMAKE_CURRENT_LIST_DIR}/src/mod_castio.c
        ${CMAKE_CURRENT_LIST_DIR}/src/castio_hls.c
        ${CMAKE_CURRENT_LIST_DIR}/src/castio_rtsp.c
    )
    target_include_directories(usermod_castio INTERFACE
        ${CMAKE_CURRENT_LIST_DIR}/..
        ${CMAKE_CURRENT_LIST_DIR}/../tsmux/src
        ${CMAKE_CURRENT_LIST_DIR}/../h264enc/src
        ${CMAKE_CURRENT_LIST_DIR}/../audioif/src
        ${CMAKE_CURRENT_LIST_DIR}/src
    )
    target_link_libraries(usermod_castio INTERFACE idf::freertos idf::esp_timer idf::esp_hw_support idf::lwip)
    target_link_libraries(usermod INTERFACE usermod_castio)
elseif(ESP_PLATFORM)
    message(STATUS
        "castio: skipped -- builds only on the ESP32-P4. "
        "The firmware builds without the castio module.")
endif()
