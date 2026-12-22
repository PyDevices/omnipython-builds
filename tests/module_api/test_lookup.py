# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check published tables and optional imports on Unix.

Build with --modules tsmux,jpegio,pixelops,$PWD/tests/module_api and run
builds/unix/standard/micropython tests/module_api/test_lookup.py.
"""

import gc
import struct
import sys

import jpegio
import pixelops
import tsmux
from module_api_test import (
    fake_pump_api, lookup, retain_api, retained_call, retained_owners,
)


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

# Keep the exact buffer even when the provider replaces its attribute.
class TransientProvider:
    pass


TransientProvider._api = bytearray(fake_pump_api)
sys.modules["transient_provider"] = TransientProvider
retained = retain_api("transient_provider")
expected_provider = id(TransientProvider)
expected_backing = id(TransientProvider._api)
TransientProvider._api = None
del sys.modules["transient_provider"]
del TransientProvider
gc.collect()


def owners_match(value):
    owner, backing = retained_owners(value)
    return id(owner) == expected_provider and id(backing) == expected_backing


assert owners_match(retained)
owner, backing = retained_owners(retained)
assert owner._api is None and bytes(backing) == fake_pump_api
assert retained_call(retained) == 4

# Plant each field independently after a real collection. Conservative GC can
# retain otherwise unreachable objects, so this checks the fields, not death.
for drop in (1, 2):
    class IndependentProvider:
        pass

    IndependentProvider._api = bytearray(fake_pump_api)
    sys.modules["independent_provider"] = IndependentProvider
    witness = retain_api("independent_provider", drop)
    expected_module = id(IndependentProvider)
    expected_buffer = id(IndependentProvider._api)
    IndependentProvider._api = None
    del sys.modules["independent_provider"]
    del IndependentProvider
    gc.collect()
    owner, backing = retained_owners(witness)
    assert (owner is None if drop == 1 else id(owner) == expected_module)
    assert (backing is None if drop == 2 else id(backing) == expected_buffer)
    del witness, owner, backing

print("module API checks passed")
