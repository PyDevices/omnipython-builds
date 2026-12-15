list(APPEND MICROPY_DEF_BOARD
    MICROPY_HW_BOARD_NAME="Generic ESP32S3 module with Octal-SPIRAM"
)

# The audio graph's per-block kernels in IRAM. The RGB panel's scanout keeps
# the flash and PSRAM bus busy, and kernels fetched from flash stall on it:
# rhythm909 at 48 kHz stereo rendered 179 blocks a second from flash and 232
# from IRAM, of the 375 it needs. They take 15.6 KB of internal RAM.
set(AUDIODSP_GRAPH_IRAM 1)
