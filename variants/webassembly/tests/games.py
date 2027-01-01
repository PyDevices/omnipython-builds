# SPDX-FileCopyrightText: 2027 PyDevices
#
# SPDX-License-Identifier: MIT
"""Check that the Wasm runtime has its game engine and game files offline."""

import json
import os

import firmware_info
import gamekit
import _wasm_games

assert "gamelibs" in firmware_info.PACKAGES
assert "games" in firmware_info.PACKAGES
assert callable(gamekit.run)

_wasm_games.unpack()
base = "/games/slingshot_moon/"
with open(base + "game.meta.json") as source:
    game = json.load(source)
assert os.stat(base + game["entry"])
assert os.stat("/games/launcher/menu.py")

with open(base + "game.meta.json", "w") as destination:
    destination.write("saved")
_wasm_games.unpack()
with open(base + "game.meta.json") as source:
    assert source.read() == "saved"

print("offline games: ok")
