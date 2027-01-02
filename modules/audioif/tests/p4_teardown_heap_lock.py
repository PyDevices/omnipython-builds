# SPDX-FileCopyrightText: 2027 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A bound finaliser called with the heap locked leaves a usable deinit."""

import micropython

import _audioif
from p4_teardown_writer import output


def run():
    out = output()
    try:
        finalise = out.__del__
        micropython.heap_lock()
        try:
            finalise()
        finally:
            micropython.heap_unlock()
    finally:
        out.deinit()
    assert _audioif.i2s_state() is None, "deinit left the I2S channel open"

    next_out = output()
    next_out.deinit()
    print("PASS: deinit released the channel after a heap-locked __del__")
