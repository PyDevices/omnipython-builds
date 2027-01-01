# Build the all-apps browser page

The all-apps page runs Home and every app of the
[apps repository](https://github.com/PyDevices/apps) in a browser tab. Each app
is frozen into one WebAssembly runtime, with everything it imports, so the page
fetches nothing at run time and no package comes from the index. An app that
can't work in a browser is still in, and says what it lacks.

It's published at <https://apps.omnipython.org/>, where a browser can install
it as an app and open it offline.

## Build it

```bash
./scripts/build_wasm_allapps.py --apps-ref main --omnipython-ref main --out site
```

That's the whole build. Its three inputs:

- `--apps-ref`: a branch, tag or full commit of PyDevices/apps. Its `apps/`
  folder is frozen with its shared libraries in `lib/`.
- `--omnipython-ref`: a branch, tag or full commit of PyDevices/omnipython,
  which the library of Python-only packages (OmniPython itself, vtterm and
  the rest) is built from.
- `--out`: the folder the page is written to. It's emptied first.

`--apps PATH` and `--omnipython PATH` take local checkouts instead of refs,
to try a change before it's pushed. Everything else is pinned in
[`DEPENDENCIES.lock`](https://github.com/PyDevices/omnipython-builds/blob/main/DEPENDENCIES.lock)
as for every other build: MicroPython and the patch series, LVGL, the modules
and emsdk. The fetched checkouts go in `deps/allapps/`.

The first build fetches MicroPython, LVGL and the modules as any webassembly
build does, and emsdk if `deps/` has none (see
[Build for a board](build-for-a-board.md)). Since the page carries tflite
and Object detection's runtime, a first build in a fresh clone, with emsdk
already there, took about 25 minutes; a build from scratch after that, with
the compiler cache warm, took about 6 minutes on 12 cores. Emscripten
generates its sysroot libraries on a first build, and a run stopped at 12
minutes was still doing that before linking, so a first build needs the full
25 before anything calls it hung: give a script or CI job a timeout of at least 25 minutes.
A new worktree's `deps/allapps/` has no copy of ONNX Runtime Web, so its
first build fetches it from npm again; on a slow link that alone took
16 minutes.

## What comes out

| File | What it is |
|---|---|
| `index.html` | The page. It boots into Home on an 800x480 screen. |
| `micropython.mjs`, `micropython.wasm` | The runtime, 0.3 MB and 12.3 MB (5.3 MB gzipped). |
| `micropython.wasm.provenance` | Its size, hash, patch series and the commit of every source. |
| `allapps.json` | The apps and omnipython commits it was built from, and the build's id. |
| `manifest.webmanifest`, `icon.svg`, `icon-maskable.svg` | What makes the page an installable web app: its name, icons and window. |
| `sw.js` | The service worker, which keeps the page and its runtime so it opens offline. The build writes its id into it. |
| `detect.mjs`, `ort/`, `models/` | Object detection: the page side of its `espdl`, ONNX Runtime Web 1.31.1, and the YOLOX-nano model it runs, with YOLOX's licence. |

The page takes `?width=` and `?height=` to size the screen, and `?app=clock`
to start in an app, as a restart into one does.

## Home or the watch face

By default the page opens Home, the grid of tabs. Add `?home=watch` to open
the watch face with its wheel of apps, like the Home screen on a round or
small board. This address works with releases that ship Watch as a separate
app and with releases where Clock provides the watch face and wheel. Add
`?round=1` to keep the face's text inside the circle.

```text
http://localhost:8000/?home=watch&round=1&width=240&height=240
```

In a browser the face leaves out the line that shows the date, battery,
steps and network on a board.

`?home=` takes any installed app's name, including names the launcher knows
from older releases. If the launcher cannot find the app, the page opens
Home and says so in the log. If you load the runtime from another page, set
`board_config.display_drv.round = True` before starting `appdev.lvgl` for a
round screen, and set `launcher.home` after `launcher.scan("apps")`.

## Serve it and look

Any static server works, as long as it serves `.wasm` as
`application/wasm` (Python's does):

```bash
python3 -m http.server -d site 8000
```

Then open http://localhost:8000/. Home should show its tabs within a few
seconds. Typing works once the canvas has focus: click it first.

## What goes in

The build is the webassembly port's `allapps` variant
([`variants/webassembly/allapps`](https://github.com/PyDevices/omnipython-builds/tree/main/variants/webassembly/allapps)).
Its manifest starts from the omnipython variant's content, every module
(`--modules all,pdwidgets`), then reads each app's `package.json`, as `omip`
would, and freezes what those list:

- a module of this repository is already in, through `all`;
- a package of the omnipython library is required from it, at the
  `--omnipython-ref` you named;
- an `upstream` package comes from micropython-lib, except `requests`: the
  variant's own Fetch-backed `requests` stands in for it.

`tflite` goes in as well, which `all` leaves out, so Wake word runs its model
in the page. The model files the apps look for in a `models` folder are in
the page's `/models`: Wake word's "Hey Jarvis" (`hey_jarvis.json` and
`hey_jarvis.tflite`, 52 KB), fetched at the commit `DEPENDENCIES.lock` pins
for `micro-wake-word-models`. The page asks for the microphone at the first
click or key press after an app opens it.

If the selected OmniPython source has a `GAMELIBS_REF` pin, the builder
fetches the Gamekit engine from that gamelibs release from the public library index and freezes it
into All Apps. Use `--gamelibs-index` to build against a staging index.

Then the apps repository's own `apps/manifest.py` freezes every app as the
package `frozen_apps`, which Home lists, and its `lib/` folders under their
own names. Upstream's `uasyncio` shim goes in too, as it does on boards, for
app code that imports asyncio by its old name. A package file with viper or
inline assembler can't be compiled
for this port, so it's left out, and the build says which: castdisplay goes
in without `castfast.py`, which it only imports where it's there.

## Object detection

Open Camera and choose Detect, or open Detect directly if your release
ships it as a separate app. The page freezes `espdl` and `image` as small
Python modules over `detect.mjs`. It runs
[YOLOX-nano](https://github.com/Megvii-BaseDetection/YOLOX) with
[ONNX Runtime Web](https://onnxruntime.ai/docs/tutorials/web/) on WebGPU, or
WebGL, or the CPU, whichever works first. It knows the same 80 COCO classes
as a board's YOLO11n and returns the same `(x, y, w, h, score, class)`
tuples, though the boxes it finds may differ from a board's.

Both ship in the page, so nothing comes from elsewhere. ONNX Runtime Web is
in `ort/`, taken from its npm package at the version `DEPENDENCIES.lock`
pins. The model is in `models/`: the ONNX file of the YOLOX release
`DEPENDENCIES.lock` pins, 3.7 MB, with YOLOX's licence (Apache-2.0) beside
it. The build checks both files' hashes.

The page's `/models/yolo11n_coco.espdl`, where the app looks for its model,
is a short note of where the page's model is, its size, its SHA-256 and its
licence. The model downloads only the first time the app opens, with a bar
along the top saying so, and the browser keeps it, so later opens don't
download it again.

## How it differs from the shared browser build

The shared build (the omnipython variant) is what the website, the docs'
live examples and workbench load: a runtime with the OmniPython stack, into
which each page writes its own program. It's rebuilt from the pins whenever
they change, by the WebAssembly runtime workflow.

The all-apps build is that runtime plus every app and app library, tflite
and the wake word model, 2 MB more, and a page that starts Home. You can
choose the apps and omnipython refs for a local build. In CI, the apps
version comes from the selected omnipython release's library lock.

## Use it from another site

Another page can load the published runtime instead of keeping a copy:

```js
const { loadMicroPython } = await import("https://apps.omnipython.org/micropython.mjs");
```

The runtime finds `micropython.wasm` beside itself. GitHub Pages serves both
with `Access-Control-Allow-Origin: *`, and the wasm as `application/wasm`, so
any origin may load them. Your page gets the newest published build and
boots the launcher as shown under
[Home or the watch face](#home-or-the-watch-face).

## Offline and updates

The page registers `sw.js`, which stores the page, the runtime and the icons
the first time it runs. After that it opens with no network, at any of its
addresses (`?home=watch`, `?app=clock`).

Each build has its own id, a hash of the runtime and the page files, which
`allapps.json` records and `sw.js` carries. When a new build is published,
the browser notices the changed `sw.js` the next time the page opens and
fetches the new build beside the old one. The page shows "A new version is
ready" with a Reload button; the new build takes over when you press it, or
when every window of the page has closed. The old copy is deleted then.

## What the page keeps

What apps save under `/data` stays between visits, as it does on a board:
the ZIP code Weather was given, the settings, the apps you've hidden. The
page keeps that folder in the browser's IndexedDB, for its own address, and
writes changes back every two seconds and when the page is hidden. Clearing
the site's data in the browser forgets it. Where IndexedDB is refused, as in
some private windows, `/data` lasts until the page closes and the log says
so.

Weather opens on the forecast for where the visitor is: it looks the place up
from the visitor's public IP address, as a board does when it joins a
network. Hold the screen for the ZIP pad to choose another place, which is
then kept.

## The same apps on Pyodide

<https://apps.omnipython.org/pyodide/> runs the same Home and apps on
CPython in the browser, with [Pyodide](https://pyodide.org/). It takes the
same query parameters (`?app=`, `?home=watch`, `?round=1`, `?width=`,
`?height=`) and keeps `/data` in IndexedDB the same way. It installs the
apps from PyPI when it opens, as `pip install omnipython-apps` does on a
computer, and shows each package as it installs, with a bar, before Home
starts. If one fails, the page says which and shows Python's message.

Install `packaging` in the Python environment where you run the build. The
build writes the page and the list of what it installs, each at one exact
version.

```bash
python3 -m pip install 'packaging>=26.4'
./scripts/build_pyodide_allapps.py --omnipython-version v0.10.0rc35 --out site/pyodide
```

Nothing is compiled, and no Python of the apps' own is in the folder. The
script takes Pyodide's core at the release `DEPENDENCIES.lock` pins, with
micropip, numpy, Pillow and requests from that release's own packages,
checking every file's SHA-256. It writes `pyodide.json`, which names the
PyPI releases the page installs with micropip: `omnipython-apps` and
`omnipython-applibs` at the Apps release pinned by the selected OmniPython
release's `lib-lock.json`, `omnipython` and
`omnipython-desktop` at the omnipython release, `omnipython-lvgl` and
`omnipython-audiodsp` at the tags the lock pins, and the packages that
omnipython release's `lib-lock.json` pins, and `omnipython-gamelibs` at the
Games release its `GAMELIBS_REF` names. It checks each one on PyPI
first: the version is there, it has a wheel Pyodide installs, and everything
it needs is in the list or left out on purpose, with the reason, in the
script's `LEFT_OUT`.

Pass `--apps-version` to check that the selected OmniPython release pins the
Apps release you expect. The build stops if the versions differ.

`--files` adds a file beside the page, such as a SoundFont an app reads.
`--wheel` serves a wheel you built in place of
its project's PyPI release, so you can try a package before publishing it;
CI's check fails on a page built that way.

An app that needs what CPython or a browser page lacks is left off Home or
says what's missing, as on a desktop: the REPL and Shell need `os.dupterm`,
Eye Camera needs `framebuf`, and nothing in a page can open a socket.
The MicroPython page is the quicker of the two to start; this one is for
seeing an app on CPython without installing anything.

## In CI

The [All-apps browser page](https://github.com/PyDevices/omnipython-builds/actions/workflows/wasm-allapps.yml)
workflow builds the page and checks that the runtime starts and imports
Home and the app that provides the watch face. It checks object detection
with a stand-in for ONNX Runtime (`variants/webassembly/tests/detect.mjs`)
and runs Wake word's model on a spoken "Hey Jarvis"
(`variants/webassembly/tests/wakeword.mjs`). It builds the
[Pyodide page](#the-same-apps-on-pyodide) into `pyodide/` and checks in
Chrome that it installs everything from PyPI and that Home and Clock start
(`variants/webassembly/tests/pyodide_home.py`).

The workflow uploads the finished page as the `allapps-page` artifact. On
`main` it then asks the
[apps.omnipython.org](https://github.com/PyDevices/apps.omnipython.org)
repository to publish that artifact: its workflow downloads the page from
this run and deploys it to its GitHub Pages site. No build output is
committed anywhere.

By default, the page uses the omnipython tag from `DEPENDENCIES.lock` and
the apps tag that release pins in `lib-lock.json`. Both browser runtimes use
that apps release. Publishing apps leaves the page on its current version
until an omnipython release pins a newer one.

- An `omnipython-release` event builds from the release's tag and the apps
  tag it pins.
- A pull request that changes the page's build, variant, tests, lock or
  tflite builds from the default pins for review.
- To run it by hand, choose **Run workflow**. Leave a ref empty to use its
  pin, or give any branch, tag or commit. The apps checkout must
  satisfy the selected omnipython library lock. Untick **publish** to build
  without publishing; a run from any branch but `main` never publishes.

To put an earlier build back, run apps.omnipython.org's publish workflow by
hand with the run id of the build you want: it deploys that run's artifact
again, for as long as GitHub keeps it (90 days). For an older build, run this
workflow by hand with the commits it was made from; every build's
`allapps.json` names them, and <https://apps.omnipython.org/allapps.json>
names the ones live now.

A job of your own needs the
same: a checkout of this repository, emsdk (the dev container's `install.sh`
packages, or any machine with git, Python 3 and a C toolchain, since the
build fetches emsdk at its pin), and room for the build tree. Caching `deps/`
saves fetching emsdk and the library's sources again.
