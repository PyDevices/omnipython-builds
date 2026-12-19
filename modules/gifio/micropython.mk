# gifio: play and write animated GIFs. Platform-neutral C on every port.
GIFIO_MOD_DIR := $(USERMOD_DIR)
GIFIO_DIR := $(GIFIO_MOD_DIR)/src
GIFIO_ANIMATEDGIF := $(GIFIO_MOD_DIR)/third_party/animatedgif

CFLAGS_USERMOD += -I$(GIFIO_DIR) -I$(GIFIO_ANIMATEDGIF)

# Which gifio this firmware was built from: gifio.__revision__.
GIFIO_REVISION := $(shell git -C $(USERMOD_DIR) describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS_USERMOD += -DGIFIO_REVISION='"$(GIFIO_REVISION)"'

SRC_USERMOD_C += $(GIFIO_DIR)/mod_gifio.c

# The engine and the decoder have no qstrs, so they stay out of the QSTR scan.
SRC_USERMOD_LIB_C += $(GIFIO_DIR)/gifio_core.c
SRC_USERMOD_LIB_C += $(GIFIO_ANIMATEDGIF)/gif.c
