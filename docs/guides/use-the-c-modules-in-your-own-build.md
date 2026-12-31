# Use the C modules in your own MicroPython build

You can add OmniPython C modules to MicroPython v1.29.0 with
`USER_C_MODULES`. Start with `pngio` and `ttfio` on Unix to try the build
before putting the same modules in firmware.

`gifio`, `jpegio`, `picotts`, `pixelops`, `pngio`, `pymunk`, `qrio`, `svgio`,
`tsmux` and `ttfio` each live in a repository of their own, and you name its
directory in `USER_C_MODULES`. The
modules that live here, such as `mdns` and `offheap`, go through this
repository's selector, which takes their names in `OMNIPYTHON_MODULES`.

Clone what you need into the same parent directory.

```sh
git clone --branch v1.29.0 https://github.com/micropython/micropython.git
git clone --branch v0.2.0 https://github.com/PyDevices/pngio.git
git clone --branch v0.2.0 https://github.com/PyDevices/ttfio.git
git clone https://github.com/PyDevices/omnipython-builds.git
modules_repo="$PWD/omnipython-builds"
```

## Build on Unix

Install a C compiler, GNU Make, Python 3, pkg-config and the libffi
development headers. Run these commands from the directory with the clones.

```sh
make -C micropython/ports/unix submodules
make -C micropython/mpy-cross -j4
make -C micropython/ports/unix -j4 BUILD=build-guide \
  USER_C_MODULES="$PWD/pngio $PWD/ttfio $modules_repo" OMNIPYTHON_MODULES="mdns offheap"
micropython/ports/unix/build-guide/micropython -c 'import pngio, ttfio, mdns, offheap; print(pngio.__revision__, ttfio.__revision__)'
```

Use spaces between directories and module names for Make. Each module
reports its source revision from Git, or `unknown` when you build from a
source archive outside a Git checkout.

## Build for an ESP32-P4

Install ESP-IDF v5.5.6 with the ESP32-P4 toolchain. From the same parent
directory, load ESP-IDF's environment and build the firmware.

```sh
. /path/to/esp-idf/export.sh
git -C micropython submodule update --init lib/berkeley-db-1.xx lib/micropython-lib
make -C micropython/mpy-cross -j4
parent="$PWD"
cd micropython/ports/esp32
idf.py -B build-guide -DMICROPY_BOARD=ESP32_GENERIC_P4 \
  -DUSER_C_MODULES="$parent/pngio;$parent/ttfio;$modules_repo" -DOMNIPYTHON_MODULES="displayif" build
```

Use semicolons between directories and names on CMake ports. The build
writes `build-guide/micropython.bin`.

## Choose modules for your port

The ports column describes the module build files. The stock workflow
builds on Unix and for the ESP32-P4 and Raspberry Pi Pico 2 W against
MicroPython v1.29.0. Port and board features still govern what the module
can do. For example, the Unix USB host bindings import and report an
empty set of host capabilities.

Use a fresh build directory when you change the Unix module list. If an
incremental build fails in `makeqstrdefs.py` with
`'NoneType' object has no attribute 'replace'`, use a fresh directory or apply
the [QSTR scanner patch](https://github.com/PyDevices/omnipython-builds/blob/main/patches/micropython/0017-micropython-py-makeqstrdefs-incremental-build-header-qstr.patch).

| Modules | Ports | Stock MicroPython v1.29.0 |
| --- | --- | --- |
| [`gifio`](https://github.com/PyDevices/gifio), [`jpegio`](https://github.com/PyDevices/jpegio), [`picotts`](https://github.com/PyDevices/picotts), [`pixelops`](https://github.com/PyDevices/pixelops), [`pngio`](https://github.com/PyDevices/pngio), [`pymunk`](https://github.com/PyDevices/pymunk), [`qrio`](https://github.com/PyDevices/qrio), [`svgio`](https://github.com/PyDevices/svgio), [`tsmux`](https://github.com/PyDevices/tsmux), [`ttfio`](https://github.com/PyDevices/ttfio) | Each repository's README says | Yes. Name the module's own directory in `USER_C_MODULES`. |
| `audioif` | Unix, Windows, ESP32, STM32H7 | Yes, with `audiodsp` in the build. |
| `btclassic` | Unix (loopback), ESP32 or ESP32-S31, RP2 with BTstack | Unix works with stock MicroPython. The radio backends need the patches below. |
| `cameraio` | ESP32-P4 | Yes, with the camera sensor component below. |
| `castio`, `h264enc` | ESP32-P4 | Yes. Include `pixelops`, `tsmux` and `h264enc` to use `castio`. |
| `displayif` | Unix and Windows (SDL2), ESP32, RP2, MIMXRT, SAMD, STM32 | Yes. The interfaces you can import depend on your board. |
| `mdns` | Unix, Windows, ESP32, RP2 with CYW43 Wi-Fi | Yes. |
| `offheap` | Unix, Windows, WebAssembly, ESP32 | Yes. |
| `openthread` | ESP32-S31 | Needs ESP32-S31 support, which is absent from v1.29.0. |
| `tflite` | Unix, Windows, WebAssembly, ESP32-S3/P4/S31 | Yes on Unix, ESP32-S3 and ESP32-P4 with the dependencies below. The S31 needs the port support patch. |
| `usbhost` | ESP32-S2/S3/P4/S31, STM32 GIGA R1 with the host configured, bindings on Unix and Windows | Yes on the ESP32-P4 with USB device mode disabled. Sharing a controller needs the patch below. The S31 needs the port support patch. |
| `vision` | ESP32-S3/P4 | Yes, with the dependencies below. Imports as `image`, `espdl` and, on the P4, `h264`. |

`audioif`, `btclassic`, `cameraio`, `castio`, `h264enc`, `jpegio`, `pixelops`
and `tsmux` include `module_api.h`, the header through which one C module
finds another's functions. It comes from
[micropython-natmod](https://github.com/PyDevices/micropython-natmod). Clone
it beside the others:

```sh
git clone --branch v0.2.0 https://github.com/PyDevices/micropython-natmod.git
```

Then add `MODULE_API_DIR="$PWD/micropython-natmod/natmod/include"` to the
`make` command, or `-DMODULE_API_DIR="$parent/micropython-natmod/natmod/include"`
to `idf.py`.

`castio` reads `tsmux`'s header, and `cameraio` reads `jpegio`'s and
`pixelops`', from `$modules_repo/modules`. To build either one, clone those
modules there as well, and name those folders in `USER_C_MODULES`:

```sh
git clone --branch v0.2.0 https://github.com/PyDevices/tsmux.git "$modules_repo/modules/tsmux"
```

For `audioif`, check out [audiodsp](https://github.com/PyDevices/audiodsp) at
the commit in [DEPENDENCIES.lock](https://github.com/PyDevices/omnipython-builds/blob/main/DEPENDENCIES.lock). Add its directory
to `USER_C_MODULES` and select `AUDIODSP_MODULES=audiopump` if you only need
the pump and its dependencies. Install the SDL2 development headers for
`displayif` on Unix.

For `tflite` and `vision`, check out the pinned
[ulab](https://github.com/v923z/micropython-ulab) under
`$modules_repo/modules/ulab` and add its `code` directory to
`USER_C_MODULES`. The build fetches the pinned esp-vision sources. On Unix,
the `tflite` build also fetches TensorFlow Lite Micro. The `vision` build
applies its [ESP-DL binding patches](https://github.com/PyDevices/omnipython-builds/tree/main/modules/vision/esp-vision-patches)
to a copy in the build directory.

On ESP32, use `-DEXTRA_COMPONENT_DIRS=...` to give ESP-IDF the component
dependencies before it configures the build. Pass the directories you need
as a semicolon-separated list.

| Module | Directory under `$modules_repo` |
| --- | --- |
| `cameraio` | `modules/cameraio/components` |
| `h264enc` | `modules/h264enc/components` |
| `tflite` | `modules/tflite/components` |
| `usbhost` on P4/S31 | `modules/usbhost/components` |
| `vision` | `modules/vision/components` |

The component manager downloads the dependencies. The C selector leaves
Python wrappers and drivers to your frozen manifest or filesystem. See each
[module's README](https://github.com/PyDevices/omnipython-builds/tree/main/modules) for the Python packages it uses.

To use one of Espressif's sensor drivers with `cameraio`, enable it in the
board's ESP-IDF configuration. The [cameraio README](https://github.com/PyDevices/omnipython-builds/blob/main/modules/cameraio/README.md)
shows the settings for an OV5647.

For `usbhost` on the P4, use ESP-IDF 5.5.3 or later in the 5.5 series so the
registry's USB host library can replace the bundled one. The registry version
can reset an endpoint's data toggle after clearing a stall.

## When you need a patch

On ESP32, Bluetooth Classic uses Bluedroid in place of the port's NimBLE
host. The [Bluedroid backend patch](https://github.com/PyDevices/omnipython-builds/blob/main/modules/btclassic/patches/0001-micropython-esp32-bluetooth-on-a-bluedroid-backend.patch)
lets the port use the module's BLE backend and shut it down on soft reset.
The [pairing patch](https://github.com/PyDevices/omnipython-builds/blob/main/modules/btclassic/patches/0002-micropython-extmod-bluetooth-pairing-with-ring-buffer-events.patch)
and [GATT write patch](https://github.com/PyDevices/omnipython-builds/blob/main/modules/btclassic/patches/0003-micropython-extmod-bluetooth-a-ring-buffer-write-carries-its-bytes.patch)
keep those operations working with that backend.

On RP2, the [BTstack config patch](https://github.com/PyDevices/omnipython-builds/blob/main/patches/micropython/0049-micropython-rp2-a-module-may-name-the-btstack-config.patch)
lets the module select a BTstack configuration with Classic enabled. The
[Classic link IRQ patch](https://github.com/PyDevices/omnipython-builds/blob/main/patches/micropython/0050-micropython-extmod-btstack-ble-irq-skips-classic-links.patch)
keeps BLE events off Classic connections. The
[BTstack phone-book patch](https://github.com/PyDevices/omnipython-builds/blob/main/patches/lib-btstack/0007-pbap_client-paging-search-order-format-and-the-raw-listing.patch)
supplies the paging, search and format functions that the module calls.

When USB device mode shares the host controller, the
[OTG PHY handoff patch](https://github.com/PyDevices/omnipython-builds/blob/main/patches/micropython/0039-micropython-esp32-otg-phy-handoff-for-host-mode.patch)
provides the two functions that release and restore the device PHY. You can
build a host-only image with stock MicroPython by adding
`-DMICROPY_DEF_BOARD=MICROPY_HW_ENABLE_USBDEV=0`. The
[USBDevice ring patch](https://github.com/PyDevices/omnipython-builds/blob/main/patches/micropython/0037-micropython-shared-tinyusb-ring-c-api.patch)
is only needed when you share a ring with USBDevice. The module has its own
ring for stock builds.

The [ESP32-S31 support patch](https://github.com/PyDevices/omnipython-builds/blob/main/patches/micropython-s31/0002-micropython-esp32-esp32-s31-support.patch)
adds the board, build configuration and chip support that stock MicroPython
v1.29.0 lacks. The S31 builds use ESP-IDF 6.1 and the additional patches in
that directory. For `openthread`, include its
[sdkconfig fragment](https://github.com/PyDevices/omnipython-builds/blob/main/modules/openthread/sdkconfig.esp32s31) in your
board's defaults to enable the radio and the Thread stack.
