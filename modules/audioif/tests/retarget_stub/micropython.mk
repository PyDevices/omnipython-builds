RETARGET_STUB_DIR := $(USERMOD_DIR)
SRC_USERMOD_C += $(RETARGET_STUB_DIR)/retarget_stub.c
LDFLAGS_USERMOD += -Wl,--wrap=audiopump_c_retarget
LDFLAGS_USERMOD += -Wl,--wrap=audiopump_c_park_in_write
LDFLAGS_USERMOD += -Wl,--wrap=audiopump_c_join -Wl,--wrap=audiopump_c_join_generation
LDFLAGS_USERMOD += -Wl,--wrap=audiopump_i2s_have -Wl,--wrap=audiopump_i2s_shutdown
