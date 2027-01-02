# Where each MicroPython patch belongs

Every MicroPython build here is upstream MicroPython at the commit
`DEPENDENCIES.lock` pins, plus the 126 patches in
[`patches/micropython/`](https://github.com/PyDevices/omnipython-builds/tree/main/patches/micropython).
This page sorts them by where each one belongs, so you can tell what a stock
build lacks and what is waiting for upstream. Each patch's own header says why
it exists, with what it fixed on which board.

- **Upstream (85).** A fix or build change any MicroPython user could hit,
  with no new names but `machine.CAN` (0112). Each would leave our series if
  upstream took it, though many build on an earlier patch here and won't
  apply to upstream's `master` alone.
- **Here (41).** New names, new behaviour or build plumbing for our own
  modules. Code written against them runs on OmniPython firmware only. The
  names are listed in [Names stock MicroPython doesn't
  have](../reference/micropython-additions.md).

## Behaviour that differs from stock

Six patches change what existing code sees, rather than adding a name.

- Scheduled callbacks (soft timers, `micropython.schedule()`) run on the main
  thread only, also on esp32, which has a GIL (0068), and so do socket
  callbacks such as WebREPL's (0095). Upstream runs them on whichever thread
  checks next.
- TLS, `json.load()` and `json.loads()`, and littlefs on a native block device give the GIL back
  while they work, so other threads keep running (0069, 0072, 0097).
  littlefs's native read, program and erase callbacks run without the GIL, so
  a callback that changes state other threads read changes it after the flash
  operation, not before. On esp32 FatFs is built without `FF_FS_REENTRANT`
  and only the GIL serialises it: a FAT block-device call that gives the GIL
  back needs a lock for each volume, as 0097 adds for littlefs.
- A Ctrl-C that lands in a scheduled callback also stops the code it
  interrupted (0066). Upstream stops only the callback.

## Moving the pin

When the pin moves, the series is applied to the new commit. A patch that no
longer applies either went upstream, and leaves, or needs its context brought
up to date. At the move to v1.30.0, two left because upstream fixed the same
thing: 0087 ([4b0ad01c6](https://github.com/micropython/micropython/commit/4b0ad01c6))
and 0103 ([abeb1b2f1](https://github.com/micropython/micropython/commit/abeb1b2f1)).
Four had their context brought up to date: 0089 and 0123
([fe741588e](https://github.com/micropython/micropython/commit/fe741588e)),
0096 ([e0f6c0111](https://github.com/micropython/micropython/commit/e0f6c0111))
and 0112 ([4acf0d5d9](https://github.com/micropython/micropython/commit/4acf0d5d9)).

A checkout you already have follows the pin on your next build. The build
fetches the new commit into it, by its tag for a release. Before the patches
go back on, it resets lib/tinyusb, lib/btstack and lib/micropython-lib to their
commits, so a patch that has left the series leaves no edit behind.

Two patches carry the number 0049. They apply in name order, and touch
different files.

## Every patch

Patch 0009 moved to the [ESP32-S3 JTAG debug board](../guides/build-a-troubleshooting-image.md#build-for-esp32-s3-usb-serial-jtag).

Kind is `fix`, `build` (the build or its tools), `config` (a setting),
`feature` (something new to call) or `behaviour` (above).

| Patch | Area | What it does | Kind | Belongs |
|---|---|---|---|---|
| 0001 | windows | Sockets, select and TLS on the Windows port | feature | here |
| 0002 | unix | A deeper scheduler queue for desktop display timers | config | here |
| 0003 | windows | ffi on the Windows port, and libffi build steps that stop on failure | feature | upstream |
| 0004 | webassembly | `runPythonAsync` may suspend inside a native import such as fetch | fix | upstream |
| 0005 | webassembly | The node hook's `ccall` gets argument types it accepts | fix | upstream |
| 0006 | webassembly | A `softReset()` in the JavaScript API | feature | here |
| 0007 | webassembly | A Python callback that outlives its interpreter does nothing | fix | upstream |
| 0008 | py | The lexer handles empty input without a stray token | fix | upstream |
| 0011 | esp32 | Ctrl-C over WebREPL breaks a loop that never waits | fix | upstream |
| 0012 | unix | A variant can set the default GC heap size | build | upstream |
| 0013 | windows | The REPL reads piped stdin | fix | upstream |
| 0014 | esp32 | TinyUSB 0.21, MicroPython's own tag, on the S2, S3 and P4 | build | here |
| 0015 | windows | A `_timing` module, and waits that wake on its deadline | feature | here |
| 0016 | esp32 | A `machine.Timer` that fires while it is re-initialised doesn't call NULL | fix | upstream |
| 0017 | py | An incremental build's qstr pass names its first source | fix | upstream |
| 0018 | esp32 | User-module include directories that don't exist are left out | build | upstream |
| 0019 | tools | `--list-c-modules` prints forward slashes on Windows | build | upstream |
| 0020 | py | The qstr pass takes its file lists from a response file on Windows | build | upstream |
| 0021 | tools | `mpy-tool.py` takes its frozen files from a response file on Windows | build | upstream |
| 0022 | py | The linker takes its objects from a response file on Windows | build | upstream |
| 0023 | esp32 | `BLE().active(True)` after a soft reset on a chip with no Bluetooth controller | fix | upstream |
| 0024 | shared/tinyusb | A host closing the CDC port mid-send no longer reboots the board | fix | upstream |
| 0025 | shared/tinyusb | A USB disconnect mid-send no longer reboots the board | fix | upstream |
| 0027 | esp32 | SD card transfers from unaligned buffers stay multi-sector | fix | upstream |
| 0028 | esp32 | PDM microphones: `I2S.PDM_RX` | feature | here |
| 0029 | py | Short include-directory names for the qstr pass on esp32 | build | upstream |
| 0030 | py | The qstr pass takes its arguments from a response file | build | upstream |
| 0031 | extmod | `USBDevice.speed()`, `SPEED_FULL`, `SPEED_HIGH` and a high-speed descriptor | feature | here |
| 0032 | esp32 | A full-speed ESP32-P4 device gets the full-speed PHY | fix | upstream |
| 0033 | extmod | Streaming endpoints: `USBDevice.stream()`, `USBDevice.Ring`, `feedback()`, `stream_stats` | feature | here |
| 0034 | extmod | UVC video payloads on an IN stream | feature | here |
| 0035 | shared/tinyusb | A streaming OUT endpoint can feed a C module's sink | feature | here |
| 0036 | shared/tinyusb | Video frames of any size on an IN stream | feature | here |
| 0037 | shared/tinyusb | `USBDevice.Ring` from C | feature | here |
| 0038 | lib/oofatfs | Non-ASCII file names on FAT work | fix | upstream |
| 0039 | esp32 | A C module can borrow the USB controller for host mode | feature | here |
| 0040 | py | Each user C module's own directory is searched first | build | upstream |
| 0041 | shared/tinyusb | A stream's first arm isn't counted as a dropped packet | fix | here |
| 0042 | shared/tinyusb | A stream's buffer outlives the stream | fix | here |
| 0043 | shared/tinyusb | Long CDC output no longer carries bytes past the string | fix | upstream |
| 0044 | esp32 | A new filesystem is made over stale flash | fix | upstream |
| 0045 | esp32 | `SO_KEEPALIVE` and the `TCP_KEEP*` options on sockets | feature | here |
| 0046 | py | An error printing a callback's exception doesn't stop the scheduler | fix | upstream |
| 0047 | py | A wait doesn't start with a callback ready to run | fix | upstream |
| 0048 | stm32 | The link takes its objects from a response file | build | upstream |
| 0049 | esp32 | SPI raises when a transfer can't be queued, rather than hang | fix | upstream |
| 0049 | rp2 | A board or C module can name the BTstack config | build | upstream |
| 0050 | extmod/btstack | Bluetooth Classic links stay out of BLE's IRQ | fix | upstream |
| 0051 | stm32 | H7 I2C timing from the kernel clock | fix | upstream |
| 0052 | esp32 | SD card: recover the slot and retry a failed transfer | fix | upstream |
| 0053 | esp32 | SD card: a board can set the pin drive strength | fix | upstream |
| 0054 | esp32 | SD card: stop a failed transfer before resetting the host | fix | upstream |
| 0055 | stm32 | SDIO invalidates the data cache after a DMA read | fix | upstream |
| 0056 | extmod | A websocket read doesn't block during a blocking write | fix | upstream |
| 0057 | py | No callbacks between `disable_irq()` and `enable_irq()` | fix | upstream |
| 0058 | esp32 | SD card: the LDO is released when the constructor fails | fix | upstream |
| 0059 | esp32 | USB networking (NCM) turned on from code, and `USBDevice.EP_IN_MAX` | feature | here |
| 0060 | rp2 | USB networking turned on from code, and `USBDevice.EP_IN_MAX` | feature | here |
| 0061 | shared/netutils | The DHCP server finds the message type anywhere in the options | fix | upstream |
| 0062 | shared/netutils | Each DHCP server answers only on its own interface | fix | upstream |
| 0063 | py | `micropython.repl_idle_ms()` | feature | here |
| 0064 | extmod | `os.dupterm_notify()` keeps input it has no room for | fix | upstream |
| 0065 | esp32 | A soft reset clears the dupterm slots before the heap sweep | fix | upstream |
| 0066 | py | A Ctrl-C that lands in a scheduled callback also stops the code it interrupted | behaviour | here |
| 0067 | shared/tinyusb | On the ESP32-P4 a stream keeps playing while flash is written | fix | here |
| 0068 | py | Scheduled callbacks run on the main thread only, with a GIL too | behaviour | here |
| 0069 | extmod | TLS gives the GIL back while mbedtls computes | behaviour | here |
| 0070 | esp32 | A task lent a priority is scheduled at once | fix | upstream |
| 0071 | esp32 | A collection on a P4 no longer overflows its mark stack | config | upstream |
| 0072 | extmod | A long JSON parse lets other threads in | behaviour | here |
| 0073 | nrf | SoftDevice builds get real atomic sections | fix | upstream |
| 0074 | webassembly | Ticks come from a monotonic clock | fix | upstream |
| 0075 | esp32, shared/netutils | USB networking leases name no DNS server | fix | here |
| 0076 | extmod | A websocket finishes a frame before it sends another | fix | upstream |
| 0077 | shared/tinyusb | On ESP-IDF a Ring's bytes live outside the heap | feature | here |
| 0078 | esp32 | The USB host library from the component registry on the P4 and S31 | build | here |
| 0079 | esp32 | `nic.ipconfig(default=True)` picks the default interface | feature | here |
| 0080 | esp32 | The heap leaves room in PSRAM for TLS and the network | fix | upstream |
| 0081 | py | Each allocation size starts its scan past free runs too small for it | fix | upstream |
| 0082 | shared/tinyusb | Ctrl-C reaches a program behind unread console input | fix | upstream |
| 0083 | shared/tinyusb | USB callbacks run with the scheduler held | fix | upstream |
| 0084 | esp32 | `network.LAN` builds with the Ethernet MAC turned off | build | upstream |
| 0085 | extmod | `os.statvfs()` on littlefs v2 counts each directory once | fix | upstream |
| 0086 | esp32 | An `esp32.NVS` object closes its handle when it's collected | fix | upstream |
| 0088 | unix | A dupterm stream may detach itself while the REPL waits | fix | upstream |
| 0089 | rp2 | Flash is erased and programmed on an SRAM stack | fix | upstream |
| 0090 | esp32 | `machine.unique_id()` is the factory MAC on every chip | fix | upstream |
| 0091 | webassembly | `os.dupterm`, with the page feeding its input to the REPL | feature | upstream |
| 0092 | extmod | A WebREPL upload keeps the first byte of a chunk | fix | upstream |
| 0093 | windows | `os.dupterm` streams reach the REPL | feature | upstream |
| 0094 | windows | `_thread` on Win32 threads, with a GIL | feature | upstream |
| 0095 | esp32 | Socket callbacks run on the main thread only | behaviour | here |
| 0096 | extmod | littlefs v2's lookahead and read size fit the filesystem, and `VfsLfs2(readsize=)` | feature | here |
| 0097 | extmod | Other threads run while littlefs works on a native block device | behaviour | here |
| 0098 | esp32 | A `machine.Timer` fire is never dropped when the schedule queue is full | fix | upstream |
| 0099 | esp32 | Every board with PSRAM gets the large GC mark stack | config | upstream |
| 0100 | esp32 | `BLE().active(True)` raises when the NimBLE host task can't start | fix | upstream |
| 0101 | esp32 | SD card: power-cycle a card that stops answering | fix | upstream |
| 0102 | esp32 | `BLE().active(True)` raises `ENOMEM` rather than let the controller run short | fix | upstream |
| 0104 | extmod/btstack | `BLE().active()` raises `EBUSY` rather than hang with the scheduler locked | fix | upstream |
| 0105 | webassembly | `time.sleep` and tight loops yield to the event loop and wake on Ctrl-C under Asyncify. JavaScript callbacks wait for the suspended call to finish | fix | upstream |
| 0106 | shared/tinyusb | Failed IN stream packets are sent again, and `stream_stats` counts bus errors | fix | here |
| 0107 | shared/tinyusb | The high-speed CDC REPL keeps answering when a host opens it | fix | upstream |
| 0108 | shared/tinyusb | `stream_stats` counts missed isochronous IN intervals on the ESP32-P4 | feature | here |
| 0109 | esp32 | Audio refills run between littlefs sector erases | fix | here |
| 0110 | esp32 | A light sleep releases the GPIO wake-ups it armed | fix | upstream |
| 0111 | esp32 | A hold on the ESP-Hosted chip's reset pin is let go at boot, so Wi-Fi and Bluetooth start after a deep sleep | fix | upstream |
| 0112 | esp32 | `machine.CAN` on chips with a TWAI controller, from upstream's open pull request | feature | upstream |
| 0113 | esp32 | `machine.CAN` takes `tx=` and `rx=`, USB pins are freed while CAN holds them, and the TWAI frame queue stays in flash | feature | here |
| 0114 | rp2, extmod | A littlefs call holds a lock, so both cores can use files | fix | upstream |
| 0115 | esp32 | A failed `SDCard()` constructor leaves the slot another card holds alone | fix | upstream |
| 0116 | extmod | A failed `r+` open no longer syncs an unfilled cache over the file | fix | upstream |
| 0117 | rp2 | `mem_info(1)` takes the filesystem lock before the GC's, and a board can turn the lock off | fix | upstream |
| 0118 | rp2, extmod | FAT calls and `os.sync()` take the same lock. A block device written in Python, which every SD card is on rp2, must not wait on a `micropython.schedule()` callback or on the other core while a filesystem call holds it | fix | upstream |
| 0119 | py | On rp2, a reader on the other core never misses a name or dict key while a table is rehashed | fix | upstream |
| 0120 | esp32 | With `CONFIG_SPIRAM_XIP_FROM_PSRAM`, ROMFS copies its used bytes into PSRAM instead of holding a flash mmap open | fix | upstream |
| 0121 | esp32 | Native littlefs writes and erases on the ROMFS partition mark the PSRAM copy stale | fix | here |
| 0122 | esp32, extmod | A soft reset waits up to 5 s for GIL-released native littlefs calls to finish before deleting worker threads, and restarts on timeout | fix | here |
| 0123 | rp2 | On an RP2350 with PSRAM, flash erase and program pause DMA, so a transfer reading PSRAM can't hang the board | fix | upstream |
| 0124 | py | `micropython.mem_info(1)` stopped by Ctrl-C gives back the GC and filesystem locks | fix | upstream |
| 0125 | esp32 | `machine.I2S` keeps its DMA callbacks' state in internal RAM, so it starts on an S3 with PSRAM | fix | upstream |
| 0126 | esp32 | On the ESP32-S31, partition and littlefs reads go through a flash mapping, so a USB host stream keeps its packets during a read | fix | here |
| 0127 | esp32 | The ESP32-P4 picks its USB device controller, high or full speed, at boot | feature | here |
| 0128 | esp32 | SD card: drive strength and power pin are set for each ESP32-P4 slot | fix | upstream |
| 0129 | esp32 | ESP-Hosted's SDIO pins can be set at run time, kept in NVS | feature | here |
| 0130 | esp32, py | On an ESP32-P4 running code from PSRAM, the GC heap grows at most 512 KB at a time, leaving room for other PSRAM users | config | here |
| 0134 | esp32 | Generic P4 firmware loads the main task stack and SD card defaults from NVS at boot | feature | here |
