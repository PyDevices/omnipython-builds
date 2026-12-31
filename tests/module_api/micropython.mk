# Built only when tests/module_api is explicitly selected.
API_TEST_DIR := $(USERMOD_DIR)
SRC_USERMOD_C += $(API_TEST_DIR)/module_api_test.c
MODULE_API_DIR ?= $(API_TEST_DIR)/../../modules/.micropython-natmod/natmod/include
CFLAGS_USERMOD += -I$(MODULE_API_DIR) -I$(API_TEST_DIR)/../../modules/audioif/src
