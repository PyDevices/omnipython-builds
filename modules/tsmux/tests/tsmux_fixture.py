# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Read access units from the canned Annex B stream."""

AUD = b"\x00\x00\x00\x01\x09"


def access_units(data):
    """Split an Annex B stream at its access-unit delimiters (dropped: tsmux adds its own)."""
    starts = []
    i = data.find(AUD)
    while i >= 0:
        starts.append(i)
        i = data.find(AUD, i + 1)
    aus = []
    for k, s in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(data)
        body = data[s + len(AUD) + 1:end]          # skip the AUD and its one payload byte
        aus.append(body)
    return aus


def is_key(au):
    i = au.find(b"\x00\x00\x01")
    while i >= 0:
        if au[i + 3] & 31 == 5:
            return True
        i = au.find(b"\x00\x00\x01", i + 3)
    return False
