# pymunk: 2D physics on Chipmunk2D, with pymunk's API. Platform-neutral C on
# every port.
PYMUNK_MOD_DIR := $(USERMOD_DIR)
PYMUNK_DIR := $(PYMUNK_MOD_DIR)/src
PYMUNK_CP_DIR := $(PYMUNK_MOD_DIR)/vendor/chipmunk

# Chipmunk in single precision: a float, not a double, on every board's FPU.
# Its headers are -isystem: CircuitPython's boards build under -Werror=undef and the
# headers test macros only Apple defines.
CFLAGS_USERMOD += -I$(PYMUNK_DIR) -isystem $(PYMUNK_CP_DIR)/include -DCP_USE_DOUBLES=0

# Chipmunk turns CP_USE_CGTYPES on for Apple targets, and that forces doubles on
# 64-bit whatever CP_USE_DOUBLES says. Only Apple's headers read this define.
CFLAGS_USERMOD += -DCP_USE_CGTYPES=0

# Which pymunk this firmware was built from: pymunk.__revision__.
PYMUNK_REVISION := $(shell git -C $(USERMOD_DIR) describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
CFLAGS_USERMOD += -DPYMUNK_REVISION='"$(PYMUNK_REVISION)"'

SRC_USERMOD_C += $(PYMUNK_DIR)/mod_pymunk.c

# Chipmunk has no qstrs, so it stays out of the QSTR scan.
PYMUNK_CP_SRC := $(filter-out $(PYMUNK_CP_DIR)/src/prime.h,$(wildcard $(PYMUNK_CP_DIR)/src/*.c))
SRC_USERMOD_LIB_C += $(PYMUNK_CP_SRC)

# Chipmunk is upstream's code. It compares floats and mixes precisions, which
# CircuitPython's board ports refuse under -Werror=float-equal and the unix port
# under -Wdouble-promotion, so its objects build without warnings, and without
# its debug-only checks (NDEBUG). mod_pymunk.c keeps every warning on, apart
# from the includes of Chipmunk's headers.
$(eval $(BUILD)/$(notdir $(PYMUNK_MOD_DIR))/vendor/chipmunk/src/%.o: CFLAGS += -w -DNDEBUG -include $(PYMUNK_DIR)/pymunk_alloc.h)
$(eval $(BUILD)/$(notdir $(PYMUNK_MOD_DIR))/src/mod_pymunk.o: CFLAGS += -DNDEBUG -Wfloat-equal)

# Test build: fail any one allocation on request (tests/test_pymunk_pressure.py).
# Small pools give it many allocations to fail.
ifeq ($(PYMUNK_FAULT_INJECT),1)
CFLAGS_USERMOD += -DPYMUNK_FAULT_INJECT=1 -DCP_BUFFER_BYTES=1024
endif
