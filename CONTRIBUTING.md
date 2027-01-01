# Contributing to omnipython-builds

This repository holds our patches to one pinned MicroPython release, our
variants, the C modules that live only here, and the command that builds it all.
A documentation fix, a provenance update, or a narrowly scoped variant or module
fix is a good first contribution.

## Where things are

| Path | What's there |
|---|---|
| [`build.py`](build.py) | The build command. [`build_mp.py`](build_mp.py) runs it with the same arguments and output. |
| [`DEPENDENCIES.lock`](DEPENDENCIES.lock) | The exact sources a firmware set is built from, one pin per line (everything a build fetches when it's missing): the MicroPython commit the patches apply to, the modules, omnipython-lvgl, esp-vision and the toolchains. [`scripts/pins.py`](scripts/pins.py) reads it for every script and workflow. |
| [`modules/`](modules) | The module manifest, `all/`, `tflite/` and `vision/` (esp-vision's), the modules linked or cloned at their `DEPENDENCIES.lock` pins, and the C modules that live only here: `audioif`, `cameraio`, `castio`, `displayif`, `h264enc`, `mdns`, `offheap`, `usbhost`. Each has its own README and tests. |
| `modules/.omnipython-lvgl` | LVGL, its bindings and its ports, which `--modules lvgl` compiles: the sibling checkout, linked, or its `DEPENDENCIES.lock` commit, fetched. |
| [`patches/`](patches) | The patch series and `apply_patches.py`. |
| [`variants/`](variants), [`boards/`](boards) | Our variants and board folders for MicroPython and CircuitPython. |
| [`scripts/`](scripts) | `pins.py`, `exercise_build.sh`, `release_firmware.py`, `stage_firmware_page.py`, `serve_workbench.sh`, `freeze_list.py`, `update_provenance.py`, `ci_scope.py`, `wasm_provenance.py`. |
| [`tests/`](tests) | The unit tests for `build_mp.py` and `build.py`, the scripts, the provenance record and `lib-overrides`. |
| [`.devcontainer/`](.devcontainer) | One dev container per port. |
| [`docs/`](docs) | The documentation site. |

The reference pages in [the docs](docs/index.md)
describe what each of these does.

## Rules

- Upstream is pinned. Moving the `micropython` line of `DEPENDENCIES.lock` re-validates every patch.
- Never hand-edit a patched tree. Change the patch and prepare again.
- Patches are justified in their headers.
- The build code in `build.py`, `build_micropython.py` and `build_circuitpython.py` names no version and
  no setting. Pins move in `DEPENDENCIES.lock`. ESP32 settings live in sdkconfig fragments found by
  convention.
- Publishing binaries is a separate decision from this source repository.

Published packages lead, and the locks follow. A firmware round
([Release firmware](.github/workflows/release-firmware.yml), manual or Monday)
and an All Apps page build from the locks
([All-apps browser page](.github/workflows/wasm-allapps.yml), manual with no
omnipython ref) start by filling both from the newest published releases with
`scripts/fill_locks.py`. Nobody moves a lock by hand between builds. The
[Pin drift workflow](.github/workflows/lock-drift.yml) runs first, fills the
locks, checks they agree, and keeps the result as the `resolved-locks`
artifact; the build jobs then run from those files, so the check is green by
construction. Three things hold it back:

- A release has to be complete: its GitHub uploads and the PyPI wheels the
  [All Apps page](docs/guides/build-the-all-apps-page.md#the-same-apps-on-pyodide)
  installs on its pinned Pyodide runtime. A newer release that's still
  waiting for them is skipped.
- The packages OmniPython freezes follow the OmniPython release the build
  uses. A release builds its library from the apps and audiodsp tags its own
  `lib-lock.json` names and refuses others, so the build reads that file as
  released, and the Builds lock takes the audiodsp tag it carries. Every newer
  tag, audiodsp included, is filled into OmniPython's `lib-lock.json` on
  `main` instead (the job summary lists them). It reaches a build with the next
  OmniPython release, and the Builds lock's audiodsp follows then.
- The Builds lock and the `lib-lock.json` of the OmniPython release it pins
  have to agree on audiodsp. A disagreement fails every build, and every pull
  request or push that changes the Builds lock. OmniPython's `main` may be
  ahead of that release on audiodsp, so it isn't compared.

Automatic selection compares version numbers across published finals and
prereleases. Choose `final` or `prerelease` in the workflow's `release_channel`
input to limit selection. The channel also controls which upgrades the pin
audit reports. The audit checks the exact pinned release even if it belongs
to another channel. Newer eligible releases appear in the job summary.
Missing uploads for a pinned release, a missing tag, a commit mismatch or an
unavailable audit check fails the job.

What a build used is recorded. A draft firmware Release carries the filled
`DEPENDENCIES.lock` and `lib-lock.json`, and the `resolved-locks` artifact (90
days) holds them for any run. When the whole firmware set, or the page, builds
on `main`, [Record locks](.github/workflows/record-locks.yml) opens one pull
request here and one in OmniPython with the rows the fill moved; merging them
makes each lock the last build's. Start it by hand with the `run_id` of a
build to print those pull requests without opening them. A build from a pull request, a release's page build, and a page build
that names an omnipython ref don't fill or record: the page builds read
`lib-lock.json` at the omnipython ref they build, and list the pins that trail
in the job summary.

The firmware canary also fills locks after a module release notification and
every day. It builds a P4 Panel and an S3 LCD7 with CircuitPython, plus a GIGA
Display Shield, a Pico and a 16 MB ESP32-S3 with MicroPython. Its job summary names
the release that requested the run and shows which pins advanced. It fills the
locks exactly as the firmware round does, so a passing canary means those cells
will build in the round. It keeps its build artifacts and resolved locks
for inspection, with no release or lock pull requests.

To repeat a build, start the workflow on the commit or tag of the earlier
build and tick `use_recorded_lock`: it builds from `DEPENDENCIES.lock` as
committed there, without filling it. The drift check then reads `lib-lock.json` at
the `omnipython-lib` tag that file pins, the same one the build uses. The recorded lock of a firmware set is
attached to its Release. For an All Apps page, also pass `apps_ref` with the
apps tag its job summary names.

### Move a lock outside a build

When a repository needs a newer dependency before the next build, move the
rows yourself with `scripts/move_locks.py`. It picks the newest release whose
GitHub uploads and PyPI files are all there, and leaves a row alone when it's
already at that release or ahead of it. Only the changed tags and commits
differ in the files. Use `--channel final` or `--channel prerelease` to select
from one channel, and add `--dry-run` to see the rows it would change.
In this order (the two locks must end up agreeing on audiodsp, and the Builds
lock pins the OmniPython release that carries the library lock):

1. In a checkout of [OmniPython](https://github.com/PyDevices/omnipython), run
   `python3 <this checkout>/scripts/move_locks.py --library-lock lib-lock.json`.
   Open a pull request for the change and merge it.
2. Run **Prepare release** in OmniPython with the next pre-release version,
   merge the pull request it opens, and run **Tag release**. Wait for the
   release to publish its wheel.
3. In this repository, run `python3 scripts/move_locks.py`. It moves the
   audiodsp, pygraphics, omnipython-lvgl and `omnipython-lib` rows, each
   commit together with its tag, so `omnipython-lib` takes the release from
   step 2. Open a pull request and merge it.
4. Run the **Pin drift** workflow on `main` to check the result.

## Run the tests

The build code's unit tests decide things before any build, such as when a build
directory has to be wiped. They need no toolchain, but `test_build_mp`, `test_pixel_formats` and
`test_natmod_gen_init` read gifio, jpegio, pixelops, pngio, qrio and tsmux in
`modules/`, so run any build
first, which fetches them at their `DEPENDENCIES.lock` pins:

```bash
PYTHONPATH=tests python3 -m unittest test_build_mp test_freeze_list -v
PYTHONPATH=tests python3 -m unittest test_provenance -v
PYTHONPATH=tests python3 -m unittest test_release_firmware test_stage_firmware_page test_ci_scope -v
PYTHONPATH=tests python3 -m unittest test_lib_overrides -v
```

Each module that lives here has its own workflow under [`.github/workflows/`](.github/workflows), named for it. The modules pinned from their own repositories run their tests in `pinned-modules.yml`, against the firmware built here.

## Change a patch

Check a patch change with `patches/apply_patches.py --check` before you commit
it. After changing a patch or moving the MicroPython pin, rewrite the record, because CI
fails on a stale file:

```bash
python3 scripts/update_provenance.py
```

## Exercise a build from a bare clone

[`scripts/exercise_build.sh`](scripts/exercise_build.sh) builds every desktop port and two esp32 boards from
a bare clone, checks the failure paths, and writes a report of what should match
on any machine. It needs no board. For a report on builds you already have, name
their folders:

```bash
scripts/exercise_build.sh --report builds/rp2/RPI_PICO2/default ...
```

## The website's WebAssembly runtime

PyDevices.github.io and workbench serve the webassembly port's `omnipython`
variant, built with every module and `pdwidgets`, which `all` leaves out because it is
opt-in and the browser would otherwise have to fetch its many files one by one. When a push to main changes what goes into it
(`DEPENDENCIES.lock`, the patch series, `modules/`, the webassembly
variant), the **WebAssembly runtime** workflow
([`wasm-runtime.yml`](.github/workflows/wasm-runtime.yml)) rebuilds it from the
pins, checks it starts under node and imports what it freezes, stamps
`micropython.wasm.provenance` with
[`scripts/wasm_provenance.py`](scripts/wasm_provenance.py), and opens a pull
request on each site. A newer one closes the older. Run it by hand from
Actions > WebAssembly runtime > Run workflow.

## Firmware sets

A firmware set is every board's flashable file, built from one commit of this
repository by the **Release firmware** workflow
([`release-firmware.yml`](.github/workflows/release-firmware.yml); the cells are
in [`scripts/release_firmware.py`](scripts/release_firmware.py), and
`release_firmware.py cells` lists them). Each cell is one `build.py` call; the
`assemble` job checks every file (checksums, the ESP image magic, the app image
inside the flash image, UF2 blocks, the vector table of a GIGA's main image and the modules in its ROMFS image) and writes `firmware.json`, which records
every file's sha256 and size, the flash offset, and the pins the set was built
from.

### Each board keeps its filesystem

Every MicroPython rp2 cell, and the esp32 cells that say so, names the
filesystem its boards keep from one release to the next (`fs`), and builds with
`--keep-fs` at that size. The other esp32 cells either let `build_mp.py` grow the
app slot to fit (`autosize`), so their filesystem can move, or keep the partition
table of their board variant (`board_table`, `--no-autosize`). An
image that outgrows the flash left beside it fails its build, which says what
size would fit, instead of shipping a set that leaves an updated board with an
empty filesystem. `assemble` checks each filesystem is where its cell says and
records it in `firmware.json`.

When an image no longer fits, build fewer modules into it, or change the cell's
`fs` on purpose. That moves the filesystem on that board, and the draft's notes
say so: they compare the set with the newest published one and name each board
whose filesystem moved.

### Build an RP2040 image with ROMFS

The RP2040 release images freeze Python to save RAM. To measure ROMFS import
cost on a Waveshare RP2040-Plus with a 1,984 KB writable filesystem, build a
local image with

```bash
./build.py --port rp2 --board WAVESHARE_RP2040_PLUS --keep-fs 1984K --rp2-romfs \
    --modules displayif,lvgl,pygraphics,omnipython,svgio,pngio,jpegio,ttfio,icons,palettes
```

The build puts the app and library image in `firmware-romfs.uf2`. Use the same
module list and filesystem size for both builds when measuring RAM.

### Build a set

Open Actions > Release firmware > Run workflow. Leave **version** empty: a set
is named for the UTC date of its run, such as `2026.12.26`, and a
later set that day takes `2026.12.26.2`, `2026.12.26.3` and so on. A name is
taken by a `firmware-<name>` tag, a Release or draft, or the current nightly.
Scheduled runs are named the same way, and pull requests use the bare date.
These builds keep the files as a run artifact for 14 days.

A pull request builds the cells its changed files reach. A change to a module
builds one cell for each chip that compiles it, and a patch builds one cell for
each chip of the ports it touches, or every port when it changes shared code.
A patch that reaches the rp2 port builds both an RP2040 and an RP2350 cell,
since code that links on an RP2350 can still fail on an RP2040. Shared files,
pins, boards and variants add one cell for each port.
[`scripts/ci_scope.py`](scripts/ci_scope.py) holds the rules, and a file it
doesn't know builds the whole set. The whole set is also built on Mondays from
the newest releases, and on the other nights from `main`'s recorded lock if
`main` has moved since its last one.

A night's set that passes its checks replaces the
[`nightly` pre-release](https://github.com/PyDevices/omnipython-builds/releases/tag/nightly).
Its manifest is `nightly-firmware.json`, so nothing that looks for a round's
`firmware.json` picks it up. It is named by date like any other set, and its
title carries that name. The `nightly` git tag moves forward with it.

A change to `DEPENDENCIES.lock` builds the cells that compile the pins that
moved, plus that one cell for each port. `PIN_CELLS` in
[`scripts/ci_scope.py`](scripts/ci_scope.py) says which cells those are. A pin
that isn't in the table builds the whole set, as does a pin added or removed or
a change to `scripts/pins.py`, and the nightly whole set catches what a subset
misses.

### Put a set on a draft Release

Tick **draft_release** when you start the run. After `assemble`, the `draft` job
attests every file (`gh attestation verify <file> --repo
PyDevices/omnipython-builds`) and creates a *draft* GitHub Release holding
the flash images, the `.elf` and `.map` of each build, and `firmware.json`. A
draft is seen only by people who can push to the repository, and GitHub makes no
tag until someone publishes it.

Don't merge a change that deletes a file in `.github/workflows` while a round
runs. GitHub then refuses the workflow's token a Release at the round's commit,
which still holds that file, so `draft` fails with HTTP 403 after every cell has
built. If that happens, start the round again from `main`.

The tag is `firmware-<name>`, such as `firmware-2026.12.26`. A set built on a
MicroPython that isn't a tagged release, or on a CircuitPython pre-release, is
drafted as a pre-release; `firmware.json` lists the reasons under
`preview_reasons`. To put such a set out as a final, tick **final_release** with
**draft_release**: the draft is then not a pre-release, `firmware.json` says
`"preview": false` so a plain `mcuctl firmware download --source omnipython`
takes it, and the notes still name the preview interpreters. Sets made before date names, such as `firmware-0.10.0rc19`,
keep their tags.

MicroPython downloads start with `omnipython-<version>-<product>`.
CircuitPython downloads start with `omnipython-<version>-cp-<board>`.
The release notes show how each previous file stem maps to the new one.

### Publish a set

Open the draft on the Releases page, give it a title that names the OmniPython
version it carries, and press Publish. That makes the tag. Keep a pre-release
marked as such and leave **Set as latest** unticked. You can download it with
`mcuctl firmware download --source omnipython --preview`. Read the notes before
publishing. They become the release description.

Decide whether a set is a final when you draft it, with **final_release**. Don't
untick pre-release on the Release page instead: `firmware.json` would still say
`"preview": true`, mcuctl would keep asking for `--preview`, and
`stage_firmware_page.py` refuses to put that set on the download page.

### Publish a burned-in set

To draft a set that has already been built and tested without rebuilding it,
open Actions > Release firmware > Run workflow, set either **from_draft** (the
tag of an existing draft or release, such as `firmware-2026.12.26.4`) or
**from_run** (the run id of an earlier Release firmware run whose `firmware`
artifact is still kept, nightly runs included), and tick **draft_release**. Tick
**final_release** as well to draft a set on preview interpreters as a final. The
run checks every file's sha256 against the source manifest, renames the files
and `firmware.json` under the new date name, attests them, and creates the draft
Release. Check the draft's notes and publish it on the Releases page.

### The download page

[`scripts/stage_firmware_page.py`](scripts/stage_firmware_page.py) writes the
site's `firmware/` page for a published set tagged `firmware-<name>`. A set marked pre-release
because its interpreters are previews goes on the page with a line saying so,
and the command it shows adds `--preview`. A final built on preview
interpreters gets the same line, but its command has no `--preview`. It
links each board's image, shows the command that writes it and lists the
desktop interpreters from the newest OmniPython final. It checks that each
release asset named in `firmware.json` exists and matches its recorded size.

```bash
python3 scripts/stage_firmware_page.py <tag> <site checkout>/firmware \
    --interpreters-from-release PyDevices/omnipython
```

## Build the docs

```bash
python3 -m venv .venv-docs
.venv-docs/bin/pip install -r docs/requirements.txt
.venv-docs/bin/sphinx-build -W --keep-going -b html docs _site
```
