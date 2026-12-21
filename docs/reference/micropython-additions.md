# Names stock MicroPython doesn't have

OmniPython firmware adds these names to MicroPython's own modules. A program
that uses them runs on OmniPython firmware, and fails on a stock build with an
`AttributeError`, `TypeError` or `ImportError`. Upstream may add the same
feature under another name, so test for the name rather than the firmware:

```python
import micropython

idle = micropython.repl_idle_ms() if hasattr(micropython, "repl_idle_ms") else -1
```

Each row names the patch in
[`patches/micropython/`](https://github.com/PyDevices/omnipython-builds/tree/main/patches/micropython)
whose header describes it in full.

| Name | Ports | Patch |
|---|---|---|
| `machine.I2S.PDM_RX`, and `ws=` optional in that mode | esp32 | 0028 |
| `machine.CAN`, with `tx=` and `rx=` pins | esp32 with a TWAI controller (other ports have the class upstream, with fixed pins) | 0111, 0112 |
| `machine.USBDevice.speed()`, `USBDevice.SPEED_FULL`, `USBDevice.SPEED_HIGH` | esp32 | 0031 |
| `machine.USBDevice.stream()`, `USBDevice.feedback()`, `USBDevice.stream_stats` | esp32 | 0033, 0106, 0108 |
| `machine.USBDevice.Ring`, with `any()`, `readinto()`, `write()` and `stats()` | esp32 | 0033 |
| `USBDevice.stream(..., frame)` for video frames, fixed or variable size | esp32 | 0034, 0036 |
| `machine.USBDevice.EP_IN_MAX` | esp32, rp2 | 0059, 0060 |
| `network.USBD_NCM` | esp32 (rp2 has it upstream) | 0059 |
| `micropython.repl_idle_ms()` | esp32 | 0063 |
| `nic.ipconfig(default=True)` | esp32 | 0079 |
| `socket.SO_KEEPALIVE`, `TCP_KEEPIDLE`, `TCP_KEEPINTVL`, `TCP_KEEPCNT` | esp32 | 0045 |
| `vfs.VfsLfs2(readsize=)` | every port with littlefs v2 | 0096 |
| The `_timing` module | windows | 0015 |
| `softReset()` on the JavaScript API object | webassembly | 0006 |

## USB headset microphone

Keep the default one-millisecond microphone interval on the ESP32-P4. At high
speed, overriding the microphone packet size selects `bInterval` 1. That
leaves just 125 µs to service the completion interrupt and arm the next
packet. A late interrupt can leave the computer recording silence even when
the microphone ring is full.

`USBDevice.stream_stats(ep)` returns `(packets, bytes, drops, errors, skipped)`
for an active stream. The fifth field counts whole service intervals missed
between successful isochronous IN transfers on the P4. A host scheduling gap
can also raise it. The samples may arrive later, so `drops` can stay at zero.
The hardware frame number wraps every 2.048 seconds, so the counter may
undercount longer gaps. Other controllers, OUT streams and feedback endpoints
report zero for `skipped`. Older firmware returns fewer fields. Use
`stats[:4]` if you only need the original four counters.

## For C module authors

Three patches give a user C module hooks that stock MicroPython lacks:
`mp_usbd_stream_sink()` feeds a streaming OUT endpoint to a C function (0035,
`MP_USBD_HAS_SINK`), the `USBDevice.Ring` has a C interface (0037,
`MP_USBD_HAS_RING_API`), and on esp32 a module can borrow the USB controller
for host mode (0039). Test the macro before you use the hook, so the module
still builds against stock MicroPython.

Behaviour that differs from stock, without a new name, is in [Where each
MicroPython patch belongs](../how-it-works/micropython-patches.md#behaviour-that-differs-from-stock).
