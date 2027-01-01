# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Play audio through a DAC: CircuitPython's `audioio`, on an STM32H7 board.

It exists on boards whose audio is a DAC rather than I2S, such as the Arduino
GIGA R1's headphone jack. Elsewhere there is no `audioio`; use
`audiobusio.I2SOut`.
"""

from typing import Any

class AudioOut:
    """The DAC output. Use `audioutility.AudioOut` for pump controls.

    Only one output can exist at a time; a second raises
    `RuntimeError("Peripheral in use")`.
    """

    playing: bool
    """True while a sample plays, paused or not."""
    paused: bool
    """True after `pause()` and before `resume()`."""

    def __init__(
        self,
        left_channel: Any,
        *,
        right_channel: Any = None,
        quiescent_value: int = 0x8000,
    ) -> None:
        """Open the DAC.

        Args:
            left_channel: The pin of the left DAC channel, such as `PA5`.
            right_channel: The pin of the right channel, such as `PA4`; None for
                one channel.
            quiescent_value: The level the output rests at. Only the default,
                0x8000 (midscale), is supported.

        Raises:
            NotImplementedError: `quiescent_value` isn't 0x8000.
            RuntimeError: An output already exists.
        """
    def __enter__(self) -> "AudioOut": ...
    def __exit__(self, *exc: Any) -> None: ...
    def deinit(self) -> None:
        """Stop playing and release the DAC.

        A write still in progress when the stop times out keeps the DAC
        until it ends. Until then a new output raises `RuntimeError`; once
        it has ended, the new output or another `deinit()` releases it.
        A soft reset releases it.
        """
    def play(self, sample: Any, *, loop: bool = False) -> None:
        """Start playing a sample, stopping any that plays. Takes a `RawSample`
        or a `WaveFile`."""
    def stop(self) -> None:
        """Stop playing."""
    def pause(self) -> None:
        """Pause playback."""
    def resume(self) -> None:
        """Carry on from where `pause()` stopped."""
