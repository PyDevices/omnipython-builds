# qrio: read QR codes from camera pictures. Platform-neutral C on every port.
QRIO_MOD_DIR := $(USERMOD_DIR)
QRIO_DIR := $(QRIO_MOD_DIR)/src

CFLAGS_USERMOD += -I$(QRIO_DIR)

# Which qrio this firmware was built from: qrio.__revision__.
QRIO_REVISION := $(shell git -C $(USERMOD_DIR) describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS_USERMOD += -DQRIO_REVISION='"$(QRIO_REVISION)"'

SRC_USERMOD_C += $(QRIO_DIR)/mod_qrio.c

# The engine and quirc have no qstrs, so they stay out of the QSTR scan.
SRC_USERMOD_LIB_C += $(QRIO_DIR)/qrio_core.c
SRC_USERMOD_LIB_C += $(QRIO_DIR)/qrio_quirc.c
