# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Drive an SPI display and attach a hardware-CS device on ESP32 DMA buses."""

from typing import Any

DC_CMD: int
DC_DATA: int
CS_ACTIVE: int
CS_INACTIVE: int

class _Device:
    """A peripheral owned by the bus that created it."""

    def write(self, buffer: Any, /) -> None:
        """Send up to 16,384 bytes under one chip-select assertion."""

    def write_readinto(self, outgoing: Any, incoming: Any, /) -> None:
        """Exchange buffers of the same byte length under one chip-select assertion."""

class SPIBus:
    def __init__(
        self,
        *,
        id: int = 2,
        baudrate: int = 24_000_000,
        polarity: int = 0,
        phase: int = 0,
        bits: int = 8,
        lsb_first: bool = False,
        soft: bool = False,
        sck: Any = -1,
        mosi: Any = -1,
        miso: Any = -1,
        command: Any = -1,
        chip_select: Any = -1,
        reset: Any = -1,
        dma: int | bool | None = None,
        swap_bytes: bool = False,
    ) -> None: ...
    def device(self, chip_select: Any, *, baudrate: int, polarity: int = 0, phase: int = 0) -> _Device:
        """Attach one peripheral to the ESP32 DMA host for the bus's lifetime."""

    def reset(self) -> None: ...
    def send(self, command: int | None = None, data: Any = None, /) -> None: ...
    def send_color(self, command: int | None = None, data: Any = None, /) -> None: ...
    def busy(self) -> bool: ...
    def wait(self) -> None: ...
    def register_callback(self, callback: Any, /) -> None: ...
    def deinit(self) -> None: ...
