# The USB host, in detail

What the host does today, where its limits are, and why it is built the way
it is. The [README](../README.md) says what usbhost is and how to build it.

Which device classes the packages drive, and which boards run them, are in
[USB host support](https://github.com/PyDevices/omnipython/blob/main/docs/reference/usb-support.md).

## Limits, and what has been proven

The controller's
FIFO split is fixed when the host starts, so `usb.core.start(classes=...)` chooses it
from what was asked for (`uvc` leans IN; `uac` without `uvc` makes room for a
speaker that declares packets of up to 400 bytes on the S2/S3, as 48 kHz
stereo dongles do (384, or 388 for one that also offers 96 kHz), and a
microphone's of up to 328; otherwise the board's Kconfig
bias), and a camera and a USB Audio 2.0 speaker cannot share one `start()`.
An endpoint bigger than the split takes is refused with `OSError` E2BIG,
and the host prints the split's limits;
concurrent sessions are bounded by a
*channel budget*, not by class -- the ESP32-S3 has eight host channels
(`OTG_NUM_HOST_CHAN`), the ESP32-P4 and S31 have sixteen, a bulk pair costs two and an interrupt IN costs
one, and every device including a hub costs one for its control pipe.
On the bench that means HID pairs with either MSC or MIDI, while MSC and
MIDI together do not fit. Note the class filter does *not* buy room: it
declines interfaces, not devices, and every enumerated device keeps its
control pipe either way -- so a hub costs two channels before carrying
anything. Host mode is proven at full speed on the ESP32-S3, and at high
speed on the ESP32-P4 with a webcam on a port that supplies 5 V and on the
[ESP32-S31](#the-esp32-s31) behind a hub; behind a high-speed hub both
reach full-speed devices at high speed (see [below](#keyboards-and-midi-controllers-behind-a-hub-on-the-esp32-p4-and-s31)). MSC now mounts as a filesystem, read-write
([`examples/usb_host_msc_simpletest.py`](../examples/usb_host_msc_simpletest.py) is the shortest, and [`examples/usb_drive_mount.py`](../examples/usb_drive_mount.py) lists a hosted stick; [`usb_drive_log.py`](../examples/usb_drive_log.py)
appends sensor lines to one and reads them back after a remount;
[`usb_drive_read.py`](../examples/usb_drive_read.py) reads a file end to end and checks its SHA-256), with
Bulk-Only Reset Recovery and REQUEST SENSE behind it, both exercised by
a deliberate device-side failure rather than assumed; HID is decoded by `usbdev-host-hid` into
key, button and movement events (the raw reports stay available through `usb.core`); and `host_stop()` on a device that was genuinely held open is now
reliable at realistic hold times (8 of 8 clean in this session's sample)
after two rounds of fixes -- the teardown now closes each class driver's
session properly instead of skipping straight to the raw device handle,
and does so with the event-pump the library's async endpoint-halt/flush
completions need, which nothing was providing once the host task's own
main loop had already exited for shutdown. A narrower race remains at
very short hold times (call `host_stop()` within a fraction of a second
of opening a session and it can still wedge), root-caused to a single
esp-idf call (`usb_host_endpoint_halt()`) blocking indefinitely -- a layer
below anything in this module's own source, not yet closed. A wedged host
now raises `OSError` instead of silently pretending to keep working
either way. Teardown's waits are bounded in milliseconds rather than ticks,
so a board built with a 1000 Hz FreeRTOS tick stops as cleanly as one at
100 Hz.
A device that stops answering a control request no longer leaves the host
half-installed: `host_stop()` powers the root port off to retire the
request the class driver gave up on, and the next `host_start()` works.
A soft reset (Ctrl-D) stops what the program left running, as MicroPython's
own `machine` peripherals do: the host and any stream open on it. The next program finds the host
stopped and its devices attach again. `host_stop()` with a microphone or
speaker stream still open no longer wedges the host.
[`tests/hardware/soft_reset_check.py`](../tests/hardware/soft_reset_check.py) checks all of it on a board.
`host_start()`'s class filter **is** now honoured -- verified both
in the intersection arithmetic and against a live device (excluded from a
class tuple, it is invisible to `host_devices()`; included, it attaches).

## How much isochronous data the host takes

An isochronous IN stream on the ESP32-P4's high-speed port carries one packet in every microframe, which is up to 7.5 MB/s with a 944-byte packet. A Logitech C920e streamed 640x480, 1280x720 and 1920x1080 MJPEG at 30 frames a second on it, 3 to 4 MB/s, and uncompressed 640x480 at 7.4 MB/s with no errors and nothing dropped.

A camera's larger alternate settings promise two or three transactions a microframe, and the host doesn't take those: ESP-IDF's controller driver doesn't set the controller's multi-transaction count, so only the first packet of each microframe arrives and every frame is torn. `usbdev.host.video` leaves those settings out. A camera that asks for more than one transaction for an MJPEG mode is streamed on the largest single-transaction setting, which works because a real MJPEG frame takes far less than the camera's worst-case reservation.

A slow stream from a webcam is usually the camera. Most lengthen the exposure in a dim room and send fewer frames than the mode says (a C920e asked for 30 a second gave 22 at 640x480, with every microframe polled and no errors). `Camera.hold_frame_rate()` turns that off.

## Keyboards and MIDI controllers behind a hub on the ESP32-P4 and S31

The P4's and the S31's host ports are high speed. Plug a keyboard, a mouse or a MIDI
controller into it directly and it works. Behind a high-speed hub, it's
reached through the hub's transaction translator, with split transactions.

That works on both, so full-speed keyboards and MIDI controllers share a
high-speed hub with a high-speed drive or webcam, each at its own speed. The P4 and the S31 build the
component registry's `espressif/usb` host library (on the P4's ESP-IDF 5.5
it replaces ESP-IDF's own copy) with a patch that adds split transactions.
To do them it runs the controller in Buffer DMA mode, which cost the drives
below 1 to 4 percent of their read rate.

On the Waveshare ESP32-P4-WIFI6-DEV-KIT's onboard hub at high speed, an
Arturia KeyStep Pro (full speed, MIDI) and a PNY flash drive (high speed)
enumerated together. The KeyStep answered 50 of 50 MIDI identity requests,
6.9 ms at the median, between the drive's reads. The drive read 8 MB in
64 KB commands at 12.8 MB/s, against 12.9 MB/s on ESP-IDF's own host library,
and a 1 MiB file read back with a matching SHA-256 (2.2 MB/s write,
4.2 MB/s read). The board's USB device on its H2 port kept carrying the REPL
to a computer meanwhile.

On the same hub, an ESP32-P4X-EYE's full-speed USB device (a CDC port from
a Python program, with nothing else running on that board) took 1 MB at
168 KB/s and echoed data back at 72 to 76 KB/s each way. A device that
NAKs between packets is asked again a microframe later while data is moving,
and once a millisecond while it's idle, so the device's own pace sets the
rate.

The EYE also posed as a USB Audio 2.0 headset (48 kHz, 16-bit stereo,
196-byte packets each way) on that hub, with the PNY drive reading
continuously beside it. For 60 seconds the P4 played a 1 kHz tone to it and
recorded the 750 Hz tone it sent back, while the drive read about 510 MB at
8.5 MB/s. Both tones arrived at the right pitch and level. In each of two
runs, one or two of the 60,000 microphone packets came back as errors; with
the headset alone, none did.

A P4 firmware built on ESP-IDF's own host library refuses such a device, and
the console shows `Connected device is FS, transaction translator (TT) is not
supported`. There, or whenever you'd rather, start the host at full speed: the
hub then runs at full speed too and passes those devices straight through.
On the DEV-KIT's hub that way the KeyStep enumerated and the drive read at
0.9 MB/s:

```python
import usb.core

usb.core.start(full_speed=True)
```

High-speed devices on the same hub still work then, at full-speed bandwidth
(12 Mbit/s): a webcam negotiates a smaller or more compressed mode, and a
flash drive copies more slowly. So leave it off when everything on the bus is
high speed, or when the slow device is plugged straight into the port. It
takes effect when the host starts; to change it, `usb.core.stop()` and start again. On
the ESP32-S2 and S3 the port is full speed already, and the option changes
nothing. Under the hood it sets the controller's `HCFG.FSLSSupp` bit before
the port is powered.

### Change speed across a reset on the WIFI6 DEV-KIT

On the Waveshare ESP32-P4-WIFI6-DEV-KIT, don't change `full_speed` between
two starts in one run. The onboard hub (a CH334F) runs from the board's 3.3 V
rail, its power pins aren't wired to the chip, and the sockets' 5 V is always
on, so nothing the P4 does can take power away from it. `host_stop()` and
`host_port_cycle()` only clear the controller's port-power bit, which stops
the P4 driving the bus; they don't reset the hub. Once, a host that ran at
high speed, stopped and started again with `full_speed=True` left the hub
answering nothing at either speed, and neither `machine.reset()` nor
`host_port_cycle()` brought it back; removing the board's power did
([#121](https://github.com/PyDevices/omnipython-builds/issues/121)).

A hard reset between the two speeds is a different sequence, and it works:
after a high-speed run and a hard reset, the hub, a drive and a MIDI
controller enumerated at full speed again. The other direction, full speed and then
high speed in one run, is untested.

So `usb.core.start()` refuses a change of speed within one run on this
board. It raises `USBError` before it touches the host, so the host that is
running keeps running, and the message says what to do. Stopping and starting
at the same speed works, and so does changing `classes`. The check remembers
the speed for as long as the interpreter runs, so a soft reset forgets it.
Choose the speed once, and reset the board before you start at the other one. If H3 sends the host straight to the lower socket the hub
isn't in the path, and `usb.core.start(full_speed=..., force=True)` skips the
check.

## The ESP32-S31

The S31's USB OTG controller is high speed on a UTMI PHY, like the P4's, with
sixteen host channels and 896 lines of FIFO, so it gets the P4's larger FIFO
split and `full_speed=True`. On ESP-IDF 6 the host library comes from the
component registry as `espressif/usb`, which the S31's build pins and patches
with split transactions, so full- and low-speed devices behind a high-speed hub
work at high speed.

On the Waveshare ESP32-S31-Touch-LCD-4.3C the host port is the 4-pin header
J3: GND, D+, D- and the board's 5 V, through 2.2 Ω series resistors. Its
USB-C is the serial console only. Wire J3 to a USB-A socket or a hub's
upstream cable; a powered hub keeps the devices' current off the board's 5 V.

Behind a powered four-port hub on J3, at full speed (`full_speed=True`):

- a flash drive mounted, took a 1 MiB file and read it back with a matching
  SHA-256, at about 610 KB/s write and 690 KB/s read;
- a Logitech C920e streamed 640x480 MJPEG at about 15 frames a second;
- a USB MIDI keyboard's note-on and note-off messages arrived as its keys
  were played;
- another board's CDC serial console answered a REPL round trip.

At high speed (`usb.core.start()`), with split transactions, the hub, the
drive and the camera enumerated at high speed and the MIDI keyboard and an
ESP32-P4 board's full-speed USB device (CDC serial, MIDI and a keyboard) at
full speed, all on the same hub:

- the C920e streamed 1280x720 MJPEG for 40 seconds with no packet errors and
  every frame whole, at 14.9 frames a second (29 with
  `Camera.hold_frame_rate()`), while the P4 board's 399 MIDI notes and 39 key
  presses, sent ten a second, arrived; one note was lost when the reading
  program paused for 358 ms and the sending board's buffer filled;
- the P4 board's CDC port echoed 20 of 20 round trips in 5 ms (median) and
  8 KB back at 17 KB/s;
- the drive read at 5.0 MB/s, against 5.2 MB/s without split transactions. The hub on J3
changed speed both ways between starts, and the WIFI6 DEV-KIT's check
doesn't apply to the S31.

The S31's firmware has no `machine.USBDevice`, so `usbdev.host.audio` and
`usbdev.host.video` take their stream ring from `_usbhost.Ring`, which is
`USBDevice.Ring` itself on a firmware that has one.

A full-speed USB headset works behind the high-speed hub too. An ESP32-P4
board posing as a USB Audio 2.0 headset (48 kHz, 16-bit stereo, 196-byte
packets each way) sat on the same hub as the C920e. For 60 seconds the S31
played a 1 kHz tone to it and recorded the 750 Hz tone it sent back, while
the camera streamed 1280x720 MJPEG. Each side heard its tone at the right pitch and level, with
no packet missing, repeated or out of place, and all 901 camera frames
arrived whole.

A full- or low-speed device's isochronous and interrupt endpoints share the
translator's full-speed bus time with the other such devices behind the same
hub, and one isochronous OUT endpoint is all a translator takes. A stream
that doesn't fit is refused when it starts, with ENOSPC (errno 28) in the
`OSError`, and the console says the translator has no room left. Stop
another stream on that hub, or plug the device into a different hub.

## Host and device at once on the ESP32-P4

An ESP32-P4 can be a USB host on one connector and a USB device on another,
with traffic on both at once. The P4 has two USB controllers. The host runs
on the high-speed one, and a board built with `MICROPY_HW_USB_HS (0)` puts
TinyUSB's device on the full-speed one, which the host never touches. Starting
and stopping the host leaves the device attached, so the REPL, a MIDI port or
a sound card stays up on the computer.

Before starting the host automatically, call `usb.core.computer_attached()`.
It returns True when a computer has configured the USB device on the
controller the host would take over. Use it to leave the computer's serial
port or other USB connection running on a shared port, such as the native
USB connector on the ESP32-P4-WIFI6-Touch-LCD-4B. The query leaves the port
as it is. It returns False with a separate device controller, before the
computer configures the device, and on older firmware without the query.
It can stay True after the computer's cable is pulled, because the firmware
doesn't watch the connector's power and a pulled cable looks like a sleeping
computer. A program that waits for False may then wait until the board
restarts.
An explicit `usb.core.start()` still follows the usual rules for starting
the host.

On the Waveshare ESP32-P4-WIFI6-DEV-KIT, the `WIFI6_DEV_KIT_H2` variant puts
the device on the USB-C marked "USB1.1 Type-C", which is wired to GPIO24 and
GPIO25, and the host on the USB-A sockets. Out of reset the full-speed
controller gets the PHY on GPIO26 and GPIO27, and USB Serial/JTAG gets GPIO24
and GPIO25. The variant swaps them at boot by setting `sw_hw_usb_phy_sel` and
`sw_usb_phy_sel` in `LP_SYS`'s USB control register (the `USB_PHY_SEL` eFuse
is unburnt, so it doesn't swap them first). The `WIFI6_DEV_KIT` variant keeps
the default, with the device on GPIO26 and GPIO27. On another P4 board, wire
the device's USB-C to the pair your build gives the full-speed controller.

On the DEV-KIT's `WIFI6_DEV_KIT_H2` build, the device ran as a MIDI port
beside the REPL's serial port, with two MIDI devices behind the host's hub: a
keyboard, and a second board sending 20 notes a second. For ten minutes the
board echoed each of 24,900 messages from the computer back to it and wrote
each one to both hosted devices, and passed 12,060 notes from the second board
on to the computer. None went missing, arrived twice or came out of order, and
no transfer failed. Echoes took 2.4 ms at the median and 16 ms at the 99th
percentile, at worst 40 ms.

A board that polls its touch panel over I2C while its device sends resets
within a minute ([#408](https://github.com/PyDevices/omnipython-builds/issues/408)).
The ten minutes above ran with the touch reads turned off.

## Why the events are drained rather than delivered

The design decision most likely to surprise a reader is that USB events are
buffered in C and drained by Python, instead of arriving as callbacks. That is a measurement, not a preference.

On ESP32 a C callback reaches Python through `mp_sched_schedule`. Measured on
an ESP32-S3 at a 1 kHz event rate:

| Load during the 3 s window | Events delivered | Lost | Worst stall |
|---|---|---|---|
| Python bytecode | 2999 / 3000 | 0% | 1.0 ms |
| `sha256` over 120 KB | 720 / 3002 | 76% | 11.9 ms |
| Flash file writes | 7 / 4070 | **99%** | **1537 ms** |

While the VM sits inside one long C call, no scheduled callback runs at all —
and MSC block writes, display flushes and audio buffering are exactly the
workloads `usbhost` exists to serve. A ring buffer written from interrupt context
cannot be starved that way: a late poll costs latency, which the application
controls, rather than data. Overflow is reported rather than passing in
silence, because the mechanism it replaces failed silently.
