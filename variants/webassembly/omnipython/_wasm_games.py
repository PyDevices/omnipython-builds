# SPDX-FileCopyrightText: 2027 PyDevices
#
# SPDX-License-Identifier: MIT
"""Make the bundled browser games available to their file-based launcher."""

import os


def unpack():
    """Restore missing game files. Keep existing files and saved progress."""
    from _wasm_game_files import FILES

    directories = {"/"}
    for name, data in FILES:
        parts = ("games/" + name).split("/")
        parent = "/"
        for part in parts[:-1]:
            path = parent + part + "/"
            if path not in directories:
                # The browser filesystem returns Emscripten's errno values.
                if part not in os.listdir(parent):
                    os.mkdir(path[:-1])
                directories.add(path)
            parent = path
        if parts[-1] not in os.listdir(parent):
            with open(parent + parts[-1], "wb") as destination:
                destination.write(data)
