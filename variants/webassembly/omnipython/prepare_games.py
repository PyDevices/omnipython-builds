# SPDX-FileCopyrightText: 2027 PyDevices
#
# SPDX-License-Identifier: MIT
"""Stage the OmniPython-pinned Gamekit and browser game files for freezing."""

import hashlib
import json
import re
import shutil
from pathlib import PurePosixPath
from urllib.request import urlopen

INDEX = "https://lib.omnipython.org"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+|\.dev[0-9]+)?")
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
PATH = re.compile(r"[a-zA-Z0-9_./-]+")
DIGEST = re.compile(r"[0-9a-f]{8,64}")


def package(index, name, version):
    if not NAME.fullmatch(name) or not VERSION.fullmatch(version):
        raise ValueError(f"Invalid browser package reference: {name}@{version}")
    url = f"{index}/package/py/{name}/{version}.json"
    with urlopen(url, timeout=60) as source:
        metadata = json.load(source)
    if metadata["version"] != version:
        raise ValueError(f"{url} does not describe {name} {version}")
    return metadata


def read_files(index, metadata, cache, allowed):
    for label, digest in metadata["hashes"]:
        path = PurePosixPath(label)
        if not PATH.fullmatch(label) or str(path) != label or path.is_absolute() or ".." in path.parts:
            raise ValueError(f"Invalid browser package path: {label}")
        if not allowed(path):
            continue
        if not DIGEST.fullmatch(digest):
            raise ValueError(f"Invalid browser package hash for {label}: {digest}")
        cached = cache / digest
        if cached.is_file():
            data = cached.read_bytes()
        else:
            with urlopen(f"{index}/file/{digest[:2]}/{digest}", timeout=60) as source:
                data = source.read()
        if not hashlib.sha256(data).hexdigest().startswith(digest):
            raise ValueError(f"Browser package hash mismatch for {label}: {digest}")
        if not cached.exists():
            cached.write_bytes(data)
        yield path, data


def prepare_games(omnipython, output, cache, index=INDEX):
    version = (omnipython / "GAMELIBS_REF").read_text().strip().removeprefix("v")
    index = index.rstrip("/")
    cache.mkdir(parents=True, exist_ok=True)
    staging = output.with_name("browser-games-stage")
    shutil.rmtree(staging, ignore_errors=True)
    engine = staging / "gamelibs"
    (engine / "gamekit").mkdir(parents=True)

    def engine_file(path):
        return len(path.parts) == 2 and path.parts[0] == "gamekit" and path.suffix == ".py"

    for path, data in read_files(index, package(index, "gamelibs", version), cache, engine_file):
        (engine / path).write_bytes(data)
    if not (engine / "gamekit" / "__init__.py").is_file():
        raise ValueError("The published gamelibs package is missing gamekit/__init__.py")
    (engine / "manifest.py").write_text(
        f'metadata(version="{version}", license="MIT")\npackage("gamekit", opt=3)\n'
    )

    def game_file(path):
        return path.suffix in {".py", ".json", ".svg", ".png"}

    bundle = package(index, "games", version)
    game_files = dict(read_files(index, bundle, cache, game_file))
    for name, release in bundle.get("deps", ()):
        metadata = package(index, name, release)
        if metadata.get("target") != "games":
            raise ValueError(f"The published {name} package does not target games/")
        for path, data in read_files(index, metadata, cache, game_file):
            if path in game_files and game_files[path] != data:
                raise ValueError(f"Browser game packages disagree on {path}")
            game_files[path] = data
    if not any(path.name == "game.meta.json" for path in game_files):
        raise ValueError("The published games bundle has no game metadata")
    games = staging / "games"
    games.mkdir()
    (games / "_wasm_game_files.py").write_text(
        "FILES = (\n" + "".join(f"    ({str(path)!r}, {data!r}),\n" for path, data in sorted(game_files.items())) + ")\n"
    )
    (games / "manifest.py").write_text(
        f'metadata(version="{version}", license="MIT")\nmodule("_wasm_game_files.py", opt=3)\n'
    )
    shutil.rmtree(output, ignore_errors=True)
    staging.rename(output)
