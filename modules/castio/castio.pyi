# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Live video from an ESP32-P4 to a screen across the room.

Hand `Hls` or `Cast` an RGB565 framebuffer. A FreeRTOS task on core 0 scales
and converts it with the PPA, encodes H.264 in hardware, muxes MPEG-TS and
sends it, so your program keeps core 1 and its frame rate, and a long redraw
can't starve the stream.

There are three ways out:

- `Rtsp` serves RTSP, as a network camera does, for VLC, ffplay, a phone, a
  monitoring app or a recorder. It takes a camera's frames as well as yours.
- `Hls` serves HLS over HTTP, for anything that plays it: VLC, ffplay, a
  browser with hls.js, a Roku.
- `Cast` sends RTP to a Miracast (Wi-Fi Display) receiver, such as a TV, once
  your code has set up the session.

The encoding and the muxing are the `h264enc` and `tsmux` modules', so a
firmware needs all of castio, h264enc, tsmux and pixelops; without one of them,
`Cast()` and `Hls()` say which is missing (`Rtsp` needs only h264enc and
pixelops). Only the ESP32-P4 has castio.
"""

__revision__: str
"""Which source this firmware was built from, from `git describe`: a release
tag, or the nearest one and the commit. "unknown" when the build had no git."""

class Rtsp:
    """Serves a camera, or what you draw, over RTSP.

    Point a viewer at `rtsp://<board>:8554/` (any path works). Each viewer
    takes RTP over UDP or interleaved in its RTSP connection, whichever it
    asks for; the second gets through firewalls. All viewers share one
    encode. A viewer that falls half a second behind loses whole frames up
    to the next keyframe rather than lagging further, and the others don't
    notice.

    A camera fills `buffer` on the PPA, with no copy on the CPU, and in the
    encoder's own format when the server was opened with `yuv420=True`::

        buf = rtsp.buffer()
        if buf is not None:
            camera.capture_scaled(buf, 1280, 720, yuv420=True)
            rtsp.offer()

    A frame you drew is copied in with `offer(framebuffer)`. The task takes a
    new frame only while someone watches, so `buffer` returns None, and a
    loop like the one above rests, when no one does.

    Opened with `audio_rate`, it serves a sound track beside the video, as
    G.711 mu-law at 8 kHz, which every RTSP viewer and recorder plays. Hand
    it each piece of microphone sound with `offer_audio` as it comes in.

    Only one H.264 encoder exists, so `Rtsp`, `Hls`, `Cast` and an
    `h264enc.Encoder` exclude each other: the second raises `OSError`.
    """

    def __init__(
        self,
        width: int,
        height: int,
        *,
        fps: int = 25,
        gop: int = 0,
        bitrate: int = 2_000_000,
        port: int = 8554,
        clients: int = 4,
        yuv420: bool = False,
        audio_rate: int = 0,
    ) -> None:
        """Open the encoder and the buffers. Nothing is served until `start`.

        Args:
            width: Frame width, a multiple of 16.
            height: Frame height, a multiple of 16.
            fps: Frames per second, 1 to 60.
            gop: Frames from one keyframe to the next, 1 to 255; 0 means two
                seconds' worth. A viewer that joins gets a keyframe at once
                whatever this is.
            bitrate: Target bits per second, shared by every viewer.
            port: The RTSP port. RTP over UDP goes from ports 6970 and 6971.
            clients: How many viewers may connect at once, 1 to 8.
            yuv420: Frames come in the encoder's own packed YUV420, as
                `capture_scaled(..., yuv420=True)` writes them, rather than
                RGB565. That saves the task a PPA pass on every frame: a
                1280x720 camera runs at 25 fps this way.
            audio_rate: The rate of the sound you will offer, 8000, 16000,
                24000, 32000, 40000 or 48000; 0 serves video alone.

        Raises:
            ValueError: An argument is out of range.
            OSError: The H.264 encoder is busy, or `h264enc` is not in the
                firmware.
            MemoryError: The buffers did not fit.
        """
    def start(self) -> None:
        """Start serving.

        Raises:
            RuntimeError: It is already running.
            OSError: A port can't be listened on, or the firmware has no
                network.
        """
    def buffer(self) -> memoryview | None:
        """Lend the frame the task will encode next, to fill in place.

        Fill it, for example with `cameraio.Camera.capture_scaled`, then call
        `offer` with no argument.

        Returns:
            `width * height * 2` bytes of native-order RGB565
            (`width * height * 3 // 2` of YUV420 with `yuv420`), or None
            while the task still holds the last frame.
        """
    def offer(self, framebuffer: bytes | bytearray | memoryview | None = None, /) -> bool:
        """Give the task a finished frame to encode.

        Args:
            framebuffer: A frame in the same format as `buffer`, at least
                as long, copied in. Leave it out to hand
                over what you filled through `buffer`.

        Returns:
            True when the frame was taken, False when the task was busy.

        Raises:
            ValueError: The framebuffer is too small, or there is none and
                `buffer` wasn't called.
        """
    def offer_audio(self, samples: bytes | bytearray | memoryview, /) -> int:
        """Give the server sound that has just come in.

        Its time on the stream is now, so offer each piece as soon as it is
        read, 20 to 40 ms at a time.

        Args:
            samples: 16-bit native-order mono at `audio_rate`.

        Returns:
            How many samples it took; 0 while the server isn't running.

        Raises:
            ValueError: The server was opened without `audio_rate`.
        """
    def force_idr(self) -> None:
        """Make the next frame a keyframe."""
    def stats(self) -> dict[str, int | bool]:
        """Count what the task has done.

        Returns:
            A dict with `frames` encoded, `offers` taken, `requests` and
            `sessions` seen, `drops` (frames a slow viewer lost), `viewers`
            playing and clients `connected`, the PPA's and encoder's times
            `ppa_us` and `enc_us` in microseconds, `udp_errno` (the last
            error a UDP send gave, which only delays the packet; 0 if none),
            `audio_packets` of sound made (20 ms each) and `audio_lost`
            (those the task fell a second behind on), and `running`.
        """
    def stop(self) -> None:
        """Stop serving and disconnect every viewer."""
    def close(self) -> None:
        """Stop serving and free the encoder and the buffers."""

class Hls:
    """Serves what you draw as live HLS over HTTP.

    `start` serves `/stream.m3u8` and its `seg<N>.ts` segments. Call `offer`
    after each frame you draw. The task forces a keyframe every `target`
    milliseconds and cuts a segment at each one. It keeps the last eight
    segments in PSRAM and lists the newest `segments` in the playlist.

    Only one H.264 encoder exists, so a second `Hls`, a `Cast` or an
    `h264enc.Encoder` raises `OSError` while another has it.
    """

    def __init__(
        self,
        width: int,
        height: int,
        *,
        fps: int = 20,
        bitrate: int = 2_000_000,
        segments: int = 3,
        target: int = 900,
        port: int = 8090,
        path: str | None = None,
    ) -> None:
        """Open the encoder and the buffers. Nothing is served until `start`.

        Args:
            width: Frame width, a multiple of 16.
            height: Frame height, a multiple of 16.
            fps: Frames per second, 1 to 60.
            bitrate: Target bits per second.
            segments: How many segments the playlist lists, 1 to 6.
            target: How long a segment lasts, in milliseconds, 300 to 10000.
            port: The HTTP port.
            path: A folder to serve under as well, such as "/run7", which also
                gives `/run7/stream.m3u8`. A TV caches by URL, so give each
                run its own. Starts with "/", under 32 characters.

        Raises:
            ValueError: An argument is out of range.
            OSError: The H.264 encoder is busy, or `h264enc` or `tsmux` is
                not in the firmware.
            MemoryError: The buffers did not fit.
        """
    def start(self) -> None:
        """Start serving.

        Raises:
            RuntimeError: It is already running.
            OSError: The port can't be listened on, or the firmware has no
                network.
        """
    def offer(self, framebuffer: bytes | bytearray | memoryview) -> bool:
        """Give the task a finished frame to encode.

        It copies the frame into a back buffer, so the task never reads a
        frame you are still drawing. A frame offered while the task still
        holds the last one is skipped, not queued.

        Args:
            framebuffer: Native-order RGB565 pixels, at least
                `width * height * 2` bytes.

        Returns:
            True when the frame was taken, False when the task was busy.
        """
    def stats(self) -> dict[str, int | bool | str]:
        """Count what the task has done.

        Returns:
            A dict with `frames`, `offers`, `requests` and `overruns`, the
            PPA's and encoder's times `ppa_us` and `enc_us` in microseconds,
            `running`, and `player`, a description of the last client.
        """
    def stop(self) -> None:
        """Stop serving."""
    def close(self) -> None:
        """Stop serving and free the encoder and the buffers."""

class Cast:
    """Sends a framebuffer as RTP to a Miracast (Wi-Fi Display) receiver.

    Your code does the discovery and the RTSP exchange; once the receiver has
    answered PLAY, `start` begins sending and the session is idle in Python.
    The stream is `tsmux`'s: program 1, H.264 on PID 0x100, and, with
    `audio=True`, 48 kHz stereo LPCM.

    With audio, the track rides the video's clock. Feed it 10 ms blocks with
    `feed_audio`, or give it an audiodsp `audiopump.Tap` with `set_tap` and the
    task reads the pump itself. The task keeps the track on the wall clock by
    dropping or inserting one 10 ms block at a time, never by jumping.

    Or hand it frames one at a time: `start` with None in place of the
    framebuffer, then fill `buffer` and `offer` it. Each frame is encoded as
    soon as it comes, so a camera's scaler can write straight into the frame
    the encoder reads, in the encoder's own YUV420 with ``yuv420=True``.

    Only one H.264 encoder exists, so a second `Cast`, an `Hls` or an
    `h264enc.Encoder` raises `OSError` while another has it.
    """

    def __init__(
        self,
        width: int,
        height: int,
        *,
        canvas_w: int = 0,
        canvas_h: int = 0,
        fps: int = 30,
        gop: int = 30,
        bitrate: int = 3_000_000,
        qp_min: int = 10,
        qp_max: int = 45,
        out_size: int = 0,
        audio: bool = False,
        yuv420: bool = False,
    ) -> None:
        """Open the encoder. Nothing is sent until `start`.

        Args:
            width: Frame width, a multiple of 16, 80 to 1920.
            height: Frame height, a multiple of 16, 80 to 2032.
            canvas_w: With `canvas_h`, a larger black picture to centre the
                frame on. 0 means no canvas.
            canvas_h: See `canvas_w`.
            fps: Frames per second.
            gop: Frames from one IDR (key) frame to the next.
            bitrate: Target bits per second.
            qp_min: Lowest quantiser.
            qp_max: Highest quantiser.
            out_size: The most bytes one access unit may take, as for
                `h264enc.Encoder`. 0 sizes it for a keyframe of the canvas.
            audio: Carry a 48 kHz stereo LPCM track.
            yuv420: Offered frames are the encoder's packed YUV420
                (``width * height * 3 // 2`` bytes), as a camera's
                ``capture_scaled(..., yuv420=True)`` writes them, rather than
                RGB565. There is no canvas then, and `start` takes None.

        Raises:
            ValueError: A size is out of range, or a canvas was given with
                `yuv420`.
            OSError: The H.264 encoder is busy, or `h264enc` or `tsmux` is
                not in the firmware.
            MemoryError: A buffer did not fit.
        """
    def start(self, framebuffer: bytes | bytearray | memoryview | None, sink_ip: str, dst_port: int, src_port: int, /) -> None:
        """Begin sending, after the receiver has answered RTSP PLAY.

        Args:
            framebuffer: The RGB565 pixels to send, at least
                `width * height * 2` bytes. The task reads it as it runs, so
                keep it alive and draw into it. None: frames come through
                `buffer` and `offer` instead.
            sink_ip: The receiver's address, such as "192.168.1.30".
            dst_port: The receiver's RTP port.
            src_port: The local port to send from.

        Raises:
            RuntimeError: It is already casting.
            ValueError: The framebuffer is too small, or a `yuv420` cast was
                given one.
            OSError: The socket can't be made or bound, or the firmware has
                no network.
            MemoryError: The two frame buffers for offered frames did not fit.
        """
    def stop(self) -> None:
        """End the cast."""
    def buffer(self) -> memoryview | None:
        """The frame to fill next, for a cast started with None.

        Returns:
            A writable memoryview of the frame, 128-byte aligned for the
            scaler's DMA, or None while the task still holds the last one,
            and when no cast is taking offered frames. A loop that waits on
            it rests until the next frame is wanted.
        """
    def offer(self, frame: bytes | bytearray | memoryview | None = None, /) -> bool:
        """Hand over the next frame.

        With no argument, the `buffer` you filled; with one, a copy of
        *frame*. The task encodes it as soon as the frame rate allows, and
        sends the last one again every `set_skip` while nothing new comes.

        Returns:
            True when it was taken; False while the task holds the last one.

        Raises:
            ValueError: *frame* is too small, or there is no argument and no
                `buffer` was taken.
        """
    def force_idr(self) -> None:
        """Make the next frame an IDR frame, which a receiver joining late needs."""
    def set_bitrate(self, bps: int) -> None:
        """Change the target bitrate, from the next frame."""
    def set_fps(self, fps: int) -> None:
        """Change the frame rate, from the next frame. Values below 1 mean 1."""
    def set_skip(self, ms: int) -> None:
        """Set the longest a still picture may go without a frame.

        The cast skips frames that match the last one, but sends one at least
        this often. It starts at 500 ms.

        Args:
            ms: Milliseconds; 0 sends every frame.
        """
    def mark_dirty(self) -> None:
        """Say the picture changed, so the next frame is sent without waiting."""
    def feed_audio(self, block: bytes | bytearray | memoryview) -> bool:
        """Add one block of audio.

        Args:
            block: 10 ms of 48 kHz stereo 16-bit little-endian PCM, 1920
                bytes.

        Returns:
            True when it was taken. False when the ring is full (you are
            ahead of real time), when the cast was made without `audio`, or
            when a tap is feeding it.

        Raises:
            ValueError: The block is under 1920 bytes.
        """
    def set_sync(self, ms: int) -> None:
        """Set how far the audio may drift from the clock before it is corrected.

        Args:
            ms: Milliseconds; 0 measures the drift and never corrects it.
        """
    def set_tap(self, tap: object | None, rate: int = 48000, channels: int = 2) -> None:
        """Take the audio from an audiodsp `audiopump.Tap`, read by the task.

        Args:
            tap: The tap, or None to go back to `feed_audio`. Removing it
                needs the cast stopped.
            rate: The tap's sample rate, 24000 or 48000.
            channels: 1 or 2; it must match the tap.

        Raises:
            ValueError: The cast was made without `audio=True`, the firmware
                lacks audiodsp or audioif, the rate or channels are not
                supported or the tap's channel count differs. CircuitPython
                has no audioif, so it always raises there.
        """
    def stats(self) -> dict[str, int | bool]:
        """Count what the task has done.

        Returns:
            A dict. Video: `frames`, `fps` (times 1000), `packets`, `sent`,
            `stalls`, `idr`, `skipped`, `length` and `frame_type` of the last
            frame, the times `enc_us`, `ppa_us` and `mux_us`, and
            `offers`, the frames handed to `offer`. Audio:
            `audio_fed`, `audio_muxed`, `audio_underruns`, `audio_level`
            (blocks waiting), `audio_inserted`, `audio_dropped`,
            `audio_rejoins`, `audio_drift_ms` and `trim_ppm`. Tap: `tap_bytes`,
            `tap_lapped`, `tap_full` and `tap_hz`. And `stack_free`, the
            task's spare stack, and `running`.
        """
    def close(self) -> None:
        """Stop and free the encoder and the muxer."""
