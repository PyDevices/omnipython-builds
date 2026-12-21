# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read QR codes from camera pictures.

CircuitPython's `qrio` API. A `QRDecoder` reads a picture, from a buffer in
any of the `PixelPolicy` formats, and returns the codes in it. The buffer is
only read, and only during the call.
"""

from typing import NamedTuple, Optional, Union

__revision__: str
"""Which source this build was made from, from `git describe`: a release tag,
or the nearest one and the commit. "unknown" when the build had no git."""

class PixelPolicy:
    """What a pixel in the buffer is. The numbers are the shared pixel formats."""

    EVERY_BYTE: int
    """One byte of grey (`framebuf.GS8`, cameraio's `GRAYSCALE`). 6."""
    RGB565: int
    """Two bytes in the chip's own byte order (`framebuf.RGB565`). 1."""
    RGB565_SWAPPED: int
    """RGB565 with its two bytes the other way round. 23."""
    EVEN_BYTES: int
    """Two bytes a pixel, grey in the first: YUY2's Y. 19."""
    ODD_BYTES: int
    """Two bytes a pixel, grey in the second: UYVY's Y. 20."""

class QRInfo(NamedTuple):
    payload: bytes
    """What the code holds, exactly."""
    data_type: Union[str, int, None]
    """The encoding the code declares (an ECI), by name when it has one here,
    the number when not, and `None` when the code declares none."""

class QRPosition(NamedTuple):
    """Where a code is, in pixels: its corners clockwise from its own top left."""

    top_left_x: int
    top_left_y: int
    top_right_x: int
    top_right_y: int
    bottom_right_x: int
    bottom_right_y: int
    bottom_left_x: int
    bottom_left_y: int
    size: int
    """The code's side in modules."""

class QRDecoder:
    """Reads QR codes from pictures `width` by `height` pixels.

    Each side is 1 to 16383, and the two multiply to at most 67,108,864. A
    decoder holds about one byte a pixel and 27 KB until `deinit()`.
    """

    def __init__(self, width: int, height: int) -> None: ...
    width: int
    """The picture's width. Setting it resizes the decoder."""
    height: int
    """The picture's height. Setting it resizes the decoder."""
    def decode(self, buffer: Union[bytes, bytearray, memoryview], pixel_policy: int = ...) -> list[QRInfo]:
        """The codes in the picture that could be read. Raises `IndexError` for a
        buffer shorter than the picture, `ValueError` for a `pixel_policy` that
        isn't a `PixelPolicy`."""
    def find(self, buffer: Union[bytes, bytearray, memoryview], pixel_policy: int = ...) -> list[QRPosition]:
        """Where the codes are, without reading them."""
    def deinit(self) -> None:
        """Free the decoder's memory. Every later use raises `ValueError`."""
    def __enter__(self) -> "QRDecoder": ...
    def __exit__(self, *args: object) -> None: ...
