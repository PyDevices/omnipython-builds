MPY_DIR ?= ../../../micropython
ARCH ?= x64
MOD = _picotts
SRC = picotts_libc.c picotts_natmod.c $(notdir $(wildcard ../third_party/svox/*.c))
vpath %.c ../third_party/svox
NATMOD_DIR ?= ../../../natmod
NATMOD_LIBM = 1
NATMOD_CONFIG =
NATMOD_BINDINGS = ../src/modpicotts.c
NATMOD_BINDING_OBJ = picotts_natmod.o
NATMOD_GLOBALS = picotts_module_globals_table
CFLAGS += -I../third_party/svox -DPICO_PLATFORM=PICO_CIRCUITPY -DPICOTTS_NATMOD -fno-builtin
CFLAGS += -Wno-unused-function -Wno-unused-but-set-variable -Wno-sign-compare
include $(NATMOD_DIR)/natmod.mk
