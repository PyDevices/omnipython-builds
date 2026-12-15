# Upstream's PSRAM variant, unchanged. This board's own settings are the
# sdkconfig beside this file, which build_mp.py appends last.
include(${MICROPY_BOARD_DIR}/mpconfigvariant_SPIRAM.cmake)

# The firmware's Python libraries are imported from /rom at boot.
list(APPEND MICROPY_DEF_BOARD MICROPY_VFS_ROM=1)

# Leave the largest LVGL fonts out to make room for the board's libraries.
# Apps that ask for those sizes fall back to the next one built in.
list(APPEND MICROPY_DEF_BOARD
    LV_FONT_MONTSERRAT_24=0
    LV_FONT_MONTSERRAT_32=0
    LV_FONT_MONTSERRAT_40=0
)

# Bluetooth Receiver only decodes its cover art.
set(JPEGIO_ENCODER OFF)

# audiodsp with only the modules the kit's code imports: audiocore and
# audiopump under every sound it plays, audiomixer and synthio for Bluetooth
# Receiver's chimes, audioanalysis for its spectrum meter, and audioutility for
# OmniPython's audio channel remix. The effects, the instruments, audiograph and
# the MP3 and Vorbis decoders stay out, so importing one raises ImportError
# here; an app that needs one won't run on this firmware until it's added.
set(AUDIODSP_MODULES audiocore audiopump audiomixer synthio audioanalysis audioutility)
