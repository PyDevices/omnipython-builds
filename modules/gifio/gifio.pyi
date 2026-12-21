# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Play and write animated GIFs.

`OnDiskGif` plays a GIF file a frame at a time into one RGB565 buffer, and
`GifWriter` writes RGB565 or greyscale frames to a GIF file. Both keep
CircuitPython's `gifio` names. Neither needs displayio: pixels are plain
buffers, in the byte order displaydev framebuffers hold.

A player holds about 24 KB and its bitmap, whatever the file's size, because
it reads the file as it plays.
"""

from typing import BinaryIO

__revision__: str
"""Which source this firmware was built from, from `git describe`: a release
tag, or the nearest one and the commit. "unknown" when the build had no git."""

RGB565: int
"""`GifWriter` colorspace: two bytes per pixel, in the chip's native byte
order. What `OnDiskGif.bitmap` holds. Equal to `framebuf.RGB565`."""
RGB565_SWAPPED: int
"""`GifWriter` colorspace: RGB565 with its two bytes the other way round."""
BGR565: int
"""`GifWriter` colorspace: two bytes per pixel in native byte order, with
blue in the top five bits."""
BGR565_SWAPPED: int
"""`GifWriter` colorspace: BGR565 with its two bytes the other way round."""
GS8: int
"""`GifWriter` colorspace: one byte of grey per pixel. Equal to
`framebuf.GS8`."""
L8: int
"""CircuitPython's name for `GS8`. The same number."""

class OnDiskGif:
    """Plays an animated GIF from a file.

    Each `next_frame` draws the next frame over the last in `bitmap`,
    honouring transparency and each frame's disposal method, and reads only
    that frame's data from the file. Use it in a `with` block, or call
    `deinit` when done.

    Every property and `next_frame` raise ValueError after `deinit`.
    """

    width: int
    """Width of the GIF's canvas in pixels."""
    height: int
    """Height of the GIF's canvas in pixels."""
    bitmap: bytearray
    """The picture: `width * height` native-order RGB565 pixels, row after
    row with nothing between. The same bytearray for the life of the object,
    all zeros until the first `next_frame`. After `deinit` a bytearray you
    kept still holds the last frame and nothing writes to it again. Don't
    resize it: `next_frame` raises ValueError if you have."""
    palette: None
    """Always None. CircuitPython can hand out palette indices; this module
    always converts to RGB565."""
    frame_count: int
    """How many frames the file has."""
    duration: float
    """Seconds one pass through every frame takes: the sum of the delays
    `next_frame` returns. It stops at 2,147,483.647."""
    min_delay: float
    """The shortest delay of any frame, in seconds."""
    max_delay: float
    """The longest delay of any frame, in seconds."""

    def __init__(self, file: str | BinaryIO) -> None:
        """Open a GIF and read through it once to count its frames.

        Args:
            file: A path, or a file opened in binary mode that can seek. A
                path's file is closed by `deinit`; a file you opened stays
                open, and must stay open while you play.

        Raises:
            OSError: The file can't be opened or read.
            TypeError: The file is open in text mode.
            ValueError: The file is not a GIF, is cut short or is corrupt, or
                its canvas has more than 1,073,741,823 pixels.
            MemoryError: There is no room for the bitmap.
        """
    def next_frame(self) -> float:
        """Draw the next frame into `bitmap`.

        After the last frame it starts again from the first, on an empty
        canvas.

        Returns:
            Seconds to show this frame before the next. A frame whose
            delay is 0 gets 0.1 s; a frame with no graphic control
            extension gets 0.

        Raises:
            ValueError: The frame's data is cut short or corrupt, or the file
                has changed to another canvas size. The next call starts
                again from the first frame.
            OSError: The file can't be read.
        """
    def deinit(self) -> None:
        """Give back the decoder's memory, and close the file if a path was given.

        Safe to call twice."""
    def __enter__(self) -> OnDiskGif: ...
    def __exit__(self, *exc: object) -> None:
        """Calls `deinit`."""

class GifWriter:
    """Writes an animated GIF, a frame at a time.

    Every file uses the same 128 colours: four levels of red, eight of
    green and four of blue, or 128 greys. Frames aren't compressed, so a
    file is a little over one byte per pixel per frame. Each frame goes
    straight to the file through a 1 KB buffer.

    Use it in a `with` block, or call `deinit`: that is what finishes the
    file.
    """

    def __init__(
        self,
        file: str | BinaryIO,
        width: int,
        height: int,
        colorspace: int,
        loop: bool = True,
        dither: bool = False,
    ) -> None:
        """Start a GIF file.

        Args:
            file: A path to create, or a file opened for writing in binary
                mode. A path's file is closed by `deinit`; a file you
                opened is flushed and left open.
            width: Pixels per row, 1 to 65535.
            height: Number of rows, 1 to 65535.
            colorspace: What `add_frame` will be given: `RGB565`,
                `RGB565_SWAPPED`, `BGR565`, `BGR565_SWAPPED` or `GS8`.
            loop: True for a GIF that repeats for ever, False for one that
                plays once.
            dither: True to pattern-dither colour frames, which hides the
                steps between the 128 colours. Grey frames are never
                dithered.

        Raises:
            OSError: The file can't be created or written.
            TypeError: `colorspace` is not one of the five.
            ValueError: `width` or `height` is not 1 to 65535, or `width *
                height` is more than 1,073,741,823 pixels.
        """
    def add_frame(self, bitmap: bytes | bytearray | memoryview, delay: float = 0.1) -> None:
        """Write one frame.

        Args:
            bitmap: `width * height` pixels in the writer's colorspace, row
                after row with nothing between.
            delay: Seconds to show the frame, 0 to 655, kept to the nearest
                hundredth.

        Raises:
            IndexError: `bitmap` holds fewer than `width * height` pixels.
            ValueError: `delay` is out of range or not a number, or the
                writer is deinited.
            OSError: The file can't be written.
        """
    def deinit(self) -> None:
        """Finish the file, and close it if a path was given.

        Safe to call twice."""
    def __enter__(self) -> GifWriter: ...
    def __exit__(self, *exc: object) -> None:
        """Calls `deinit`."""
