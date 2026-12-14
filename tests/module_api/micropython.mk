# Built only when tests/module_api is explicitly selected.
API_TEST_DIR := $(USERMOD_DIR)
SRC_USERMOD_C += $(API_TEST_DIR)/module_api_test.c
CFLAGS_USERMOD += -I$(API_TEST_DIR)/../../modules -I$(API_TEST_DIR)/../../modules/audioif/src
