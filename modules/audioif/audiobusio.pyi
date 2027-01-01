# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Play audio out of an I2S bus: CircuitPython's `audiobusio`, over the audio pump.

`I2SOut` plays an audio sample, such as a `RawSample`, a `WaveFile` or a
synth, through an I2S amplifier or codec. A program written for CircuitPython's
`I2SOut` runs unchanged apart from its pins. `PDMIn` records from a PDM
microphone and exists on the STM32H7 only.

On a board whose audio is a DAC, such as the Arduino GIGA R1, `I2SOut` raises
`NotImplementedError`: use `audioio.AudioOut`.
"""

from typing import Any

class I2SOut:
    """One I2S output. Only one output can exist at a time; a second raises
    `RuntimeError("Peripheral in use")`.

    Calling `play` while playing stops the first sample. A sample ends by
    itself and `playing` goes False.
    """

    playing: bool
    """True while a sample plays, paused or not. Goes False by itself when a
    sample ends."""
    paused: bool
    """True after `pause()` and before `resume()`."""

    def __init__(
        self,
        bit_clock: Any,
        word_select: Any,
        data: Any,
        *,
        main_clock: Any = None,
        left_justified: bool = False,
        external_clock: bool = False,
    ) -> None:
        """Open the bus.

        Args:
            bit_clock: The bit clock pin.
            word_select: The word select (left/right clock) pin.
            data: The data out pin.
            main_clock: The master clock pin, for a codec that needs one.
            left_justified: Raises `NotImplementedError` when True; the bus is
                Philips-mode.
            external_clock: Raises `NotImplementedError` when True.

        Raises:
            NotImplementedError: `left_justified` or `external_clock`, or the
                board's audio is a DAC.
            RuntimeError: An output already exists.
        """
    def __enter__(self) -> "I2SOut": ...
    def __exit__(self, *exc: Any) -> None: ...
    def deinit(self) -> None:
        """Stop playing and release the bus.

        A write still in progress when the stop times out keeps the bus
        until it ends. Until then a new output raises `RuntimeError`; once
        it has ended, the new output or another `deinit()` releases it.
        A soft reset releases it.
        """
    def play(self, sample: Any, *, loop: bool = False) -> None:
        """Start playing a sample, stopping any that plays.

        Args:
            sample: An audio sample: a `RawSample`, a `WaveFile`, a `Mixer` or
                anything else that's an `audiosample`.
            loop: Start the sample over when it ends.

        Raises:
            ValueError: The sample has no frames, or its format can't be played.
        """
    def stop(self) -> None:
        """Stop playing."""
    def pause(self) -> None:
        """Pause, leaving the bus clocking zeros.

        Raises:
            RuntimeError: Nothing is playing or the audio pump did not park in time.
        """
    def resume(self) -> None:
        """Carry on from where `pause()` stopped."""

class PDMIn:
    """A PDM microphone: recorded through the STM32H7's DFSDM filter, or on an
    ESP32 through the I2S peripheral's PDM receive mode.

    On the ESP32 the PDM-to-PCM filter is on I2S0 only, so an output playing
    beside it needs `audioutility.I2SOut` with `port=1`. A chip without PDM
    receive, and every other build, raises `NotImplementedError` when you make one.
    """

    sample_rate: int
    """The rate it really runs at: the nearest the STM32 filter can divide to,
    and on an ESP32 the rate you asked for."""

    def __init__(
        self,
        clock_pin: Any,
        data_pin: Any,
        *,
        sample_rate: int = 16000,
        bit_depth: int = 8,
        mono: bool = True,
        oversample: int = 64,
        startup_delay: float | None = None,
    ) -> None:
        """Start the microphone.

        Args:
            clock_pin: The PDM clock pin.
            data_pin: The PDM data pin.
            sample_rate: The rate to record at. On an STM32H7, 8, 16, 24, 32 and
                48 kHz are exact.
            bit_depth: 8 or 16.
            mono: True records one microphone. False is an ESP32's two PDM slots,
                interleaved, and an STM32H7 raises `ValueError`.
            oversample: A multiple of 8 from 8 to 255, checked and otherwise
                unused: the decimation follows the rate.
            startup_delay: Seconds to wait for the microphone to settle, 0 to 1;
                None waits 0.11.

        Raises:
            ValueError: A setting isn't one the board supports.
            RuntimeError: A recording is already open, or the ESP32's I2S0 is in
                use.
        """
    def __enter__(self) -> "PDMIn": ...
    def __exit__(self, *exc: Any) -> None: ...
    def deinit(self) -> None:
        """Stop the microphone."""
    def record(self, destination: Any, destination_length: int) -> int:
        """Fill `destination` with samples.

        Args:
            destination: A `bytearray` or `'B'` array at 8 bits, or an `'H'`
                array at 16 bits. A signed `'b'` or `'h'` array takes signed
                samples.
            destination_length: How many samples to record.

        Returns:
            The number of samples written.

        Raises:
            ValueError: The length is negative or the buffer is too small or
                the wrong type.
        """
