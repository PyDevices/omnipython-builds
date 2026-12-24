# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A second Camera() while one is open raises EBUSY, and works once it is closed.

Run it on a board with a CSI camera and nothing else holding it. Without the
check, the second Camera() rebuilds the first one's sensor and the two
readers split its frames with no error (builds#1106).

    mcuctl run --follow -d COM119 camera_busy.py
"""

import board_config

first = board_config.camera()
frames = 0
for _ in range(5):
    first.frame(timeout=1000)
    frames += 1

try:
    board_config.camera()
except OSError as e:
    assert e.args[0] == 16, e.args  # errno.EBUSY
    print("second Camera() refused:", e.args[1])
else:
    raise AssertionError("a second Camera() opened while the first was open")

first.frame(timeout=1000)  # the first is still streaming
first.deinit()

second = board_config.camera()
second.frame(timeout=1000)
second.deinit()
second.deinit()  # twice is fine

third = board_config.camera()  # a deinited camera frees the sensor for the next
third.frame(timeout=1000)
third.deinit()
print("camera_busy: ok")
