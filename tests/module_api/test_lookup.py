# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check published tables and optional imports on Unix.

Build with --modules tsmux,jpegio,pixelops,$PWD/tests/module_api and run
builds/unix/standard/micropython tests/module_api/test_lookup.py.
"""

import struct
import sys

import jpegio
import pixelops
import tsmux
from module_api_test import lookup


def refused(name, version, size, required):
    try:
        lookup(name, version, size, required)
    except ImportError as error:
        print(name, version, size, required, error)
    else:
        raise AssertionError((name, version, size, required))


assert not hasattr(tsmux, "_standalone")

providers = [(tsmux, 7), (jpegio, 1), (pixelops, 5)]
try:
    import _audioif  # noqa: F401
    import audiopump
except ImportError:
    pass
else:
    providers.append((audiopump, 4))

for provider, slots in providers:
    data = provider._api
    assert isinstance(data, bytes)
    magic, version, size = struct.unpack("<IHH", data[:8])
    assert magic == 0x4950414D and version == 1
    assert size == len(data) == 8 + slots * struct.calcsize("P")
    print(provider.__name__, hex(magic), version, size)
    assert lookup(provider.__name__, version, size, False)
    assert lookup(provider.__name__, version, size, True)

assert not lookup("missing_api_provider", 1, 8, False)
refused("missing_api_provider", 1, 8, True)
for required in (False, True):
    refused("sys", 1, 8, required)
    refused("tsmux", 2, len(tsmux._api), required)
    refused("tsmux", 1, len(tsmux._api) + 1, required)


class Provider:
    pass


sys.modules["test_provider"] = Provider
try:
    Provider._api = bytearray(tsmux._api)
    assert lookup("test_provider", 1, 8, False)
    Provider._api[0] = 0
    refused("test_provider", 1, 8, False)
    # A valid prefix cannot vouch for missing bytes at the end.
    Provider._api = bytearray(tsmux._api[:8])
    refused("test_provider", 1, 8, False)
finally:
    del sys.modules["test_provider"]

print("module API checks passed")
