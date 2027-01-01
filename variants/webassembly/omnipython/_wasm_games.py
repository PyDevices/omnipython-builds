# SPDX-FileCopyrightText: 2027 PyDevices
#
# SPDX-License-Identifier: MIT
"""Make the bundled browser games available to their file-based launcher."""

import os
from errno import ENOENT


def unpack():
    """Restore missing game files. Keep existing files and saved progress."""
    from _wasm_game_files import FILES

    directories = set()
    for name, data in FILES:
        path = "/games/" + name
        parent = ""
        for part in path.split("/")[1:-1]:
            parent += "/" + part
            if parent not in directories:
                try:
                    os.stat(parent)
                except OSError as error:
                    if error.args[0] != ENOENT:
                        raise
                    os.mkdir(parent)
                directories.add(parent)

        try:
            os.stat(path)
        except OSError as error:
            if error.args[0] != ENOENT:
                raise
            with open(path, "wb") as destination:
                destination.write(data)
