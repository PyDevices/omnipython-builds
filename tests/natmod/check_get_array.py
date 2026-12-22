# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check the native kit's tuple and list helper on stock MicroPython."""

import natmod_test

builtin_type_error = TypeError
TypeError = ValueError

assert natmod_test.first_item(()) is None
assert natmod_test.first_item([]) is None
assert natmod_test.first_item((1, 2)) == 1
assert natmod_test.first_item([3, 4]) == 3

try:
    natmod_test.first_item(object())
except Exception as exc:
    assert type(exc) is builtin_type_error, type(exc)
else:
    raise AssertionError("expected TypeError for a non-sequence")

print("native array helper passed")
