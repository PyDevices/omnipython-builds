# castio — live video from an ESP32-P4

`import castio` streams what your app draws to a screen across the room. You
hand it an RGB565 framebuffer. It scales and converts it with the PPA,
encodes H.264 in hardware, muxes MPEG-TS and sends it, all from a FreeRTOS
task on core 0. Your app keeps core 1 and its frame rate, and a long redraw
can't starve the stream.

There are three ways out:

- `castio.Rtsp` serves RTSP, as a network camera does, for VLC, ffplay, a
  phone, a monitoring app or a recorder. It takes a camera's frames too.
- `castio.Hls` serves HLS over HTTP, for anything that plays it: VLC,
  ffplay, a browser with hls.js, a Roku.
- `castio.Cast` sends RTP to a Miracast (Wi-Fi Display) receiver, such as a
  TV, once your Python code has set up the session.

```python
import castio
hls = castio.Hls(640, 480, fps=20)
hls.start()                 # serving http://<board>:8090/stream.m3u8
while True:
    draw(frame)             # your drawing, into an RGB565 bytearray
    hls.offer(frame)        # skipped, not queued, if the encoder is busy
```

[`examples/castio_simpletest.py`](examples/castio_simpletest.py) draws a
moving square and serves it for VLC or ffplay to watch, and
[`examples/castio_rtsp_camera.py`](examples/castio_rtsp_camera.py) serves the
board's camera over RTSP.

## Build

castio is ESP32-P4 only, and every other port and chip skips it. It calls
h264enc and tsmux through their C APIs, so build all three, plus pixelops:
`--modules castio,h264enc,tsmux,pixelops`, or `--modules all`. Without one of
them, `Cast()` and `Hls()` tell you which is missing.

CircuitPython builds it on the ESP32-P4 too. Its port doesn't drive the
boards' ESP32-C6 radio yet, so there's no network, and `start()` raises
`OSError`.

## Tests

[`tests/test_castio_rtsp.c`](tests/test_castio_rtsp.c) runs the RTSP server
on a PC with tsmux's canned stream, and
[`tests/check_castio_rtsp.py`](tests/check_castio_rtsp.py) has ffmpeg play
it over TCP and UDP, two viewers at once, and checks its answers.

[`tests/test_castio_hls.c`](tests/test_castio_hls.c) runs on a PC. It
compiles `Hls`'s segmenter, playlist and HTTP server against tsmux, feeds
them tsmux's canned stream, and fetches a segment over loopback. Then
[`tests/check_castio_hls.py`](tests/check_castio_hls.py) has ffprobe decode
every segment and the playlist it served. Each step's command is in
[`castio.yml`](../../.github/workflows/castio.yml), which runs both on every
change. The encoder task and the RTSP cast need an ESP32-P4.

## `castio.Rtsp(width, height, *, fps=25, gop=0, bitrate=2_000_000, port=8554, clients=4, yuv420=False, audio_rate=0)`

`start()` serves `rtsp://<board>:8554/`, under any path. The stream is H.264
Constrained Baseline in RTP, packed as RFC 6184 says, so recorders and phones
take it as well as VLC and ffplay. Each viewer gets RTP over UDP or interleaved
in its RTSP connection, whichever it asks for. Interleaved gets through
firewalls and NAT, where UDP often doesn't: `ffplay -rtsp_transport tcp`
asks for it.

```python
import board_config, castio
camera = board_config.camera
rtsp = castio.Rtsp(1280, 720, fps=25, yuv420=True)
rtsp.start()
while True:
    buf = rtsp.buffer()     # the frame to fill next, or None while busy
    if buf is not None and camera.capture_scaled(buf, 1280, 720, yuv420=True):
        rtsp.offer()
```

`buffer()` lends the frame the task encodes next, so a camera's PPA scales
into it and the CPU copies nothing; `offer()` then hands it over. With
`yuv420=True` the frame is in the encoder's own packed YUV420, which
`capture_scaled(yuv420=True)` writes in the same pass, so the task runs no
conversion of its own. That is what lets a 1280x720 camera reach 25 fps;
in RGB565 the extra pass holds it near 18.
`offer(framebuffer)` copies a frame you drew instead. The task takes a new
frame only while someone watches, so a loop like this one rests when no one
does.

Every viewer shares one encode, so they cost the board one encoder's work and
the network their bitrate each. A viewer that falls half a second behind
loses whole frames up to the next keyframe rather than lagging further, and
the others never notice; one that starts
playing, or has lost a frame, gets a keyframe at once. `gop` (0: two seconds'
worth) sets how often keyframes come anyway. `clients` caps how many may
connect.

Give it `audio_rate`, the rate your microphone reads at, and it serves a
sound track too, as G.711 mu-law at 8 kHz: the sound every RTSP viewer and
recorder plays. Hand it each 20 ms or so of sound with `offer_audio(samples)`
as soon as you read it, since it stamps the sound with the time it arrives.
A viewer that asks for the video alone gets that. Read only the sound that
is already there: a `machine.I2S` read that waits holds the interpreter, and
the camera with it. Polling the `I2S` object once makes its reads return at
once with what has come in, as
[`castio_rtsp_camera.py`](examples/castio_rtsp_camera.py) does.

`stats()` counts frames, offers, requests, sessions and the frames slow
viewers lost (`drops`), with `viewers` playing now, the PPA's and
encoder's times, and the sound packets made and lost (`audio_packets`,
`audio_lost`). `force_idr()` makes the next frame a keyframe. `stop()` ends
every session. `close()` frees the encoder.

The encoder is the P4's only one, so `Rtsp`, `Hls`, `Cast` and an
`h264enc.Encoder` exclude each other.

## `castio.Hls(width, height, *, fps=20, bitrate=2_000_000, segments=3, target=900, port=8090, path=None)`

`start()` begins serving `/stream.m3u8` and its `seg<N>.ts` segments on
`port`, and on `<path>/stream.m3u8` when you give `path`. A TV caches by URL,
so give each run its own path. The task forces a keyframe every `target` ms
and cuts a segment at each one. It keeps the last eight segments in PSRAM and
lists the newest `segments` in the playlist.

`offer(framebuffer)` copies a finished frame into a back buffer and returns
True, or returns False while the task still holds the last one. Call it after
each frame you draw. The task never reads a frame you're still drawing.

`stats()` returns a dict that counts frames, offers, overruns and requests,
and times the PPA and the encoder. `stop()` stops serving. `close()` frees
the encoder.

## `castio.Cast(width, height, *, canvas_w=0, canvas_h=0, fps=30, gop=30, bitrate=3_000_000, qp_min=10, qp_max=45, out_size=0, audio=False, yuv420=False)`

`start(framebuffer, sink_ip, dst_port, src_port)` begins sending, after the
receiver has answered RTSP PLAY. The Wi-Fi Display session (discovery and
RTSP) stays in Python, and is idle once PLAY is answered.

A camera's frames can go to the encoder without being drawn. Start with
`None` in place of the framebuffer, then fill `buffer()` and `offer()` it,
as `Rtsp` takes them. With `yuv420=True` the frame is the encoder's own
packed YUV420, which `capture_scaled(yuv420=True)` writes, so no pixel passes
through the CPU and the task runs no conversion:

```python
cast = castio.Cast(1280, 720, fps=30, yuv420=True)
cast.start(None, sink_ip, dst_port, src_port)      # after RTSP PLAY
while True:
    buf = cast.buffer()     # None while the task holds the last frame
    if buf is not None and camera.capture_scaled(buf, 1280, 720, yuv420=True):
        cast.offer()
```

Each offered frame is encoded as soon as it comes, at most `fps` a second,
and the last one is sent again every `set_skip` while nothing new comes.

While it runs, you can call `force_idr()`, `set_bitrate(n)` and
`set_fps(n)`, and read counters from `stats()`. `stop()` ends it.

With `audio=True`, it carries a 48 kHz stereo LPCM track on the video's
clock. Feed it 10 ms blocks with `feed_audio()`, or give it an
`audiodev.pump.Tap` with `set_tap(tap, rate, channels)` and the task reads the
pump itself. `set_tap()` needs audioif in the firmware as well as audiodsp, so
it isn't on CircuitPython. The task keeps the track on the wall clock by dropping or
inserting one 10 ms block at a time, never by jumping.

The stream itself is tsmux's: see [tsmux's README](https://github.com/PyDevices/tsmux#readme).
