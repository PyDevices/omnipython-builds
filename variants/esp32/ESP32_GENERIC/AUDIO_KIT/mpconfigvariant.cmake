# Upstream's PSRAM variant, unchanged. This board's own settings are the
# sdkconfig beside this file, which build_mp.py appends last.
include(${MICROPY_BOARD_DIR}/mpconfigvariant_SPIRAM.cmake)

# A ROMFS partition for your own compiled packages: mounted at /rom, with
# /rom and /rom/lib on sys.path, and imported in place from flash.
list(APPEND MICROPY_DEF_BOARD MICROPY_VFS_ROM=1)

# LVGL without its 24, 32 and 40 px Montserrat fonts, 145 KB of flash: with
# Bluetooth Receiver's libraries frozen, the image doesn't fit the kit's 4 MB
# otherwise. Apps that ask for those sizes fall back to the next one built in.
list(APPEND MICROPY_DEF_BOARD
    LV_FONT_MONTSERRAT_24=0
    LV_FONT_MONTSERRAT_32=0
    LV_FONT_MONTSERRAT_40=0
)

# jpegio decodes only: Bluetooth Receiver decodes the phone's cover art with
# it, and nothing on the kit encodes. The encoder's 10 KB would push the image
# past its app slot and take 24 KB from the filesystem.
set(JPEGIO_ENCODER OFF)

# audiodsp with only the modules the kit's code imports: audiocore and
# audiopump under every sound it plays, audiomixer and synthio for Bluetooth
# Receiver's chimes, audioanalysis for its spectrum meter, and audioutility for
# OmniPython's audio channel remix. The effects, the instruments, audiograph and
# the MP3 and Vorbis decoders stay out, so importing one raises ImportError
# here; an app that needs one won't run on this firmware until it's added.
set(AUDIODSP_MODULES audiocore audiopump audiomixer synthio audioanalysis audioutility)
