# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Copy a native module and write its object representation evidence."""

import hashlib
import json
from pathlib import Path
import re
import sys


def write_evidence(source, asset, preprocessed):
    matches = re.findall(r"^enum \{ NATMOD_OBJECT_REPR_([ABCD]) \};$", preprocessed, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError("object representation probe did not produce exactly one result")
    source = Path(source)
    asset = Path(asset)
    if source.resolve() == asset.resolve():
        raise ValueError("release asset must be separate from the build output")
    data = source.read_bytes()
    asset.parent.mkdir(parents=True, exist_ok=True)
    asset.write_bytes(data)
    evidence = {"asset": asset.name, "sha256": hashlib.sha256(data).hexdigest(), "object_repr": matches[0]}
    Path(str(asset) + ".json").write_text(json.dumps(evidence) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: evidence.py BUILD.mpy RELEASE.mpy < preprocessed-probe")
    write_evidence(sys.argv[1], sys.argv[2], sys.stdin.read())
