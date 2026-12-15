# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The host and bare-metal RISC-V libm archives can contain code that needs a
# fixed address. Compile the math library MicroPython ships as PIC instead.
NATMOD_LIBM_ARCHIVE := $(BUILD)/natmod-libm.a
NATMOD_LIBM_NAMES := $(NATMOD_DIR)/libm_names.h
NATMOD_LIBM_SOURCES := $(wildcard $(MPY_DIR)/lib/libm_dbl/*.c)
ifneq ($(ARCH),x64)
NATMOD_LIBM_SOURCES += $(wildcard $(MPY_DIR)/lib/libm/*.c)
endif
NATMOD_LIBM_SOURCES := $(filter-out %/thumb_vfp_sqrt.c %/thumb_vfp_sqrtf.c,$(NATMOD_LIBM_SOURCES))
NATMOD_LIBM_OBJECTS := $(patsubst $(MPY_DIR)/lib/%.c,$(BUILD)/math/%.o,$(NATMOD_LIBM_SOURCES))
NATMOD_MATH_FLAGS = $(CFLAGS_ARCH) -Os -ffunction-sections -fdata-sections -fno-builtin -fno-math-errno

$(BUILD)/math/%.o: $(MPY_DIR)/lib/%.c $(NATMOD_LIBM_NAMES) $(NATMOD_DIR)/libm.mk
	$(Q)$(MKDIR) -p $(@D)
	$(ECHO) "CC $<"
	$(Q)$(CC) $(NATMOD_MATH_FLAGS) -w -include $(NATMOD_LIBM_NAMES) -c $< -o $@

$(BUILD)/math/natmod_libm.o: $(NATMOD_DIR)/natmod_libm.c $(NATMOD_DIR)/libm.mk
	$(Q)$(MKDIR) -p $(@D)
	$(ECHO) "CC $<"
	$(Q)$(CC) $(NATMOD_MATH_FLAGS) -c $< -o $@

$(NATMOD_LIBM_ARCHIVE): $(BUILD)/math/natmod_libm.o $(NATMOD_LIBM_OBJECTS)
	$(ECHO) "AR $@"
	$(Q)$(CROSS)ar rcs $@.tmp $^
	$(Q)mv $@.tmp $@

$(CONFIG_H): $(NATMOD_LIBM_SOURCES) $(NATMOD_LIBM_NAMES) $(NATMOD_DIR)/natmod_libm.c $(NATMOD_DIR)/libm.mk
$(BUILD)/$(MOD).mpy: | $(NATMOD_LIBM_ARCHIVE)
