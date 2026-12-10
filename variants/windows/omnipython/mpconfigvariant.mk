# The OmniPython windows build: upstream's dev variant (ROM text compression)
# plus what displayif's _sdl2 backend needs to link -- SDL2's MinGW
# development tree, which the work directory carries as SDL2/ beside the
# MicroPython clone. Cross-compiled with CROSS_COMPILE=x86_64-w64-mingw32-.
MICROPY_ROM_TEXT_COMPRESSION = 1
# The overlay's Windows networking patch (0001) gives the dev variant SSL over
# mbedtls; the same two lines, since this variant stands in for dev.
MICROPY_PY_SSL = 1
MICROPY_SSL_MBEDTLS = 1
# _thread, as the unix build has: Win32 threads with a GIL (patch 0094).
MICROPY_PY_THREAD = 1
export SDL2_DEV ?= $(abspath $(VARIANT_DIR)/../../../../SDL2)
FROZEN_MANIFEST ?= $(VARIANT_DIR)/manifest.py

# The executable's icon: the OmniPython interpreter icon, at 16 to 256 px, in
# place of the MicroPython logo the port's micropython.rc names. Explorer, the
# Start menu and taskbar shortcuts and every SDL window the interpreter opens
# (SDL takes a window's icon from the executable) show it. An explicit rule
# for $(BUILD)/micropython.res wins over the port's pattern rule, so no
# MicroPython file changes; APP_ICON=<path to a .ico> on the make line swaps it.
APP_ICON ?= $(abspath $(VARIANT_DIR)/../interpreter.ico)
$(BUILD)/micropython.res: $(APP_ICON)
	$(ECHO) "WINDRES $< (app icon)"
	$(Q)mkdir -p $(BUILD)
	$(Q)printf 'app     ICON    "%s"\n' "$(APP_ICON)" > $(BUILD)/app_icon.rc
	$(Q)$(WINDRES) $(BUILD)/app_icon.rc -O coff -o $@
