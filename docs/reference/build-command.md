# The build command

```text
./build.py [--interpreter {micropython,circuitpython}] [--port PORT]
              [--board BOARD] [--variant VARIANT] [--modules MODULES]
              [--flash FLASH] [--no-autosize] [--keep-fs SIZE] [--coredump] [--clean]
              [--library-checkout PATH] [--allow-unpinned-omnipython]
              [--library-source NAME=PATH]
              [--sources DIR] [--venv-cache DIR]
              [make arguments]
```

Leave out `--port` and it asks for port, board and variant. On a port that has
boards, leave out `--board` and it asks for that. `--variant` is always
optional. Leave out `--modules` and it lists [`modules/`](https://github.com/PyDevices/omnipython-builds/tree/main/modules) and asks.

## Options

| Option | Meaning |
|---|---|
| `--interpreter` | `micropython` (the default) or `circuitpython`: CircuitPython-compatible firmware from CircuitPython's own ports and boards. |
| `--port` | The port: `unix`, `windows`, `webassembly`, `esp32`, `rp2`. With `--interpreter circuitpython`, CircuitPython's own: `espressif`, `raspberrypi`, `unix` and the rest, plus `windows`, which builds `circuitpython.exe`. |
| `--board` | The board, by upstream's directory name. |
| `--variant` | A variant of the board or port: upstream's, or one of ours in [`variants/`](https://github.com/PyDevices/omnipython-builds/tree/main/variants). |
| `--modules` | A comma list of short names, full paths, or `all`. See [Modules](modules.md). |
| `--flash` | ESP32 flash size, such as `16MB`. If you pass `--port esp32` and omit `--flash`, a rerun uses the size recorded for that build directory. A fresh build uses the board's own size. |
| `--no-autosize` | esp32, rp2 and the Arduino GIGA: refuse instead of growing the firmware's share of flash. |
| `--keep-fs` | esp32 and rp2: build beside the filesystem a board already has, its size in bytes or KB (`576K`), and stop instead of moving it. See [Keep a board's files through an update](../guides/fit-firmware-on-a-small-flash.md#keep-a-boards-files-through-an-update). |
| `--coredump` | esp32: a troubleshooting build that writes a core dump to flash on a crash. Standard builds don't. |
| `--clean` | Delete this target's build directory first. With `--port esp32` and no `--flash`, use the board's own flash size. |
| `--library-checkout` | Build the library of Python-only packages from this checkout of the omnipython repository, at whatever commit it's on, instead of the pinned one. |
| `--allow-unpinned-omnipython` | In a workspace the build links the omnipython checkout beside it, and stops if that checkout isn't at the commit `DEPENDENCIES.lock` pins, naming both commits and the checkout. This option freezes the checkout's packages anyway, whatever commit it's on. Uncommitted edits in a checkout at the pinned commit don't stop the build; it warns that they are frozen in. |
| `--library-source` | `NAME=PATH`: freeze a package the library takes from another repository (`applibs`, `audioinstruments`...) from this checkout instead of its pinned tag. Repeat it for more. |
| `--sources` | A directory of checkouts you already have, each named as `DEPENDENCIES.lock` names it (`micropython`, `circuitpython`, `emsdk`, `esp-idf`...). The build uses local Git objects for [pinned clones](#local-checkouts) and fetches missing objects from upstream. It links toolchains and stops if their versions differ from the lock. Repeat for more directories. |
| `--venv-cache` | Keep CircuitPython's build venvs in this directory, one for each set of requirements, shared by every tree that builds, instead of one in each tree's `deps/`. |

Arguments it doesn't recognise go to make, such as `-j4` or `V=1`. On a
CircuitPython build they are part of the build record.

## Local checkouts

A linked Git worktree gets its own MicroPython clone so applying patches
leaves the main checkout's sibling untouched. Without `--sources`, the build
takes Git objects from that sibling when available and links other siblings
as usual.

With `--sources` or `SOURCES_DIR`, a linked worktree also clones the modules,
LVGL and the library at their `DEPENDENCIES.lock` commits. The build populates
the submodules it needs. A toolchain comes from `--sources` if it's there, and
otherwise from beside the main checkout. `--library-siblings` still takes the
library's packages from the sibling checkouts. In the main checkout, sibling links still take
precedence with or without `--sources`, and an omnipython sibling off its pin
still stops the build unless you pass `--allow-unpinned-omnipython`.

Existing links in `micropython`, `modules/<name>` and
`modules/.omnipython-lvgl` take precedence in either checkout. If you link
`micropython`, the build applies patches to the link target. Earlier versions
of the build made that link in a worktree themselves: if `micropython` is a
link there and you didn't make it, delete it and build again. To build an
edited module, you can also pass its full path in `--modules`.

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `OUT_DIR` | `builds/` | Where builds go. |
| `VARIANTS_DIR` | [`variants/`](https://github.com/PyDevices/omnipython-builds/tree/main/variants) | Where our variants are found. |
| `MODULES_DIR` | [`modules/`](https://github.com/PyDevices/omnipython-builds/tree/main/modules) | Where modules are found. |
| `JOBS` | every core | The parallelism handed to make. |
| `MSYS2_ROOT` | `C:\msys64` | On Windows, the MSYS2 whose make and MinGW gcc build the windows port. |
| `SOURCES_DIR` | none | What `--sources` gives, as a list like `PATH`. |
| `VENV_CACHE_DIR` | none | What `--venv-cache` gives. |
| `IDF_TOOLS_PATH` | `~/.espressif` | Where an esp32 build installs ESP-IDF's toolchains. |

## Output

Output lands in `builds/<port>/[<board>/]<variant>/`, and in
`builds/circuitpython/<port>/<board or variant>/` for CircuitPython. A
`--coredump` build adds `-coredump` to the variant's name. With no `--variant`
the last directory is:

| Port | Directory |
|---|---|
| esp32, rp2 | `default` |
| unix, windows, webassembly | `standard`, upstream's default variant |
| CircuitPython unix, windows | `coverage`, CircuitPython's default variant |

Each build folder holds `omnipython-build.json`, a record of every module's
commit, and the files the build made: `firmware.bin` on esp32, `firmware.uf2`
on rp2, `micropython` on unix, `micropython.exe` on windows, `micropython.mjs`
and `micropython.wasm` on webassembly.
