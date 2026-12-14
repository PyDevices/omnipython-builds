# Test module only: the portable spibus, which no desktop port builds, and
# _teardown_probe, which reports what the sweep left behind. run.py puts it
# beside displayif in a unix coverage build. No firmware includes it.

SOFT_RESET_TEST_DIR := $(realpath $(USERMOD_DIR))
SOFT_RESET_DISPLAYIF := $(realpath $(SOFT_RESET_TEST_DIR)/../..)

CFLAGS_USERMOD += -I$(SOFT_RESET_DISPLAYIF)/src/include -I$(SOFT_RESET_DISPLAYIF)/src/ports/common

SRC_USERMOD_C += \
    $(SOFT_RESET_TEST_DIR)/teardown_probe.c \
    $(SOFT_RESET_DISPLAYIF)/src/ports/common/mp_helpers.c \
    $(SOFT_RESET_DISPLAYIF)/src/ports/common/spi/mod_spibus.c
