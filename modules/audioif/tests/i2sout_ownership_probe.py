# SPDX-FileCopyrightText: 2027 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Exercise I2SOut ownership at the Unix driver's join boundary."""

from array import array
import sys

import audiobusio
import audiocore
import audiopump
import retarget_stub

sample = audiocore.RawSample(array("h", [0] * 480), sample_rate=48000)
status = bytearray(audiopump.STATUS_BYTES)


def start_foreign():
    audiopump.spawn(sample, 1 << 20, status, loop=True, pace=True)


def replace():
    assert audiopump.join(1000), "stopped output did not join"
    start_foreign()


class Interrupted(Exception):
    pass


def replace_and_raise():
    replace()
    raise Interrupted


def replace_and_reap():
    replace()
    audiopump.stop()
    assert audiopump.join(1000), "replacement did not join"


def check_running(message):
    assert audiopump.running(), message
    assert not audiopump.join(0), message


def run(case):
    out = audiobusio.I2SOut(0, 1, 2)
    try:
        out.play(sample, loop=True)
        if case == "free":
            retarget_stub.arm_join(replace_and_reap)
            try:
                out.play(sample, loop=True)
            except ValueError as exc:
                assert "already spawned" in str(exc), exc
                raise AssertionError("play refused a free pump slot")
            assert out.playing, "play did not start a new pump"
        elif case in ("stop", "deinit"):
            audiopump.stop()
            replace()
            getattr(out, case)()
            check_running(case + " stopped a foreign pump")
        elif case == "deinit-reentry":
            def during_deinit():
                assert audiopump.join(1000), "stopped output did not join"
                try:
                    out.play(sample, loop=True)
                except RuntimeError as exc:
                    assert "output is stopping" in str(exc), exc
                else:
                    raise AssertionError("play re-entered deinit on the same output")
                # Raw callers can still spawn against the existing channel.
                start_foreign()
                retarget_stub.set_fake_i2s(True)

            retarget_stub.arm_join(during_deinit)
            out.deinit()
            try:
                check_running("deinit stopped the replacement spawned during its wait")
                assert retarget_stub.i2s_shutdowns() == 0, "deinit closed the replacement's channel"
                audiopump.stop()
                assert audiopump.join(1000), "replacement did not join"
                out.deinit()
                assert retarget_stub.i2s_shutdowns() == 1, "deinit failed to close the idle channel"
            finally:
                retarget_stub.set_fake_i2s(False)
        elif case == "exception":
            retarget_stub.arm_join(replace_and_raise)
            try:
                out.stop()
            except Interrupted:
                pass
            else:
                raise AssertionError("the join exception did not escape")
            assert not out.playing, "interrupted stop left stale playback state"
            out.deinit()
            check_running("deinit after an interrupted stop stopped a foreign pump")
        else:
            raise ValueError(case)
    finally:
        audiopump.stop()
        assert audiopump.join(1000), "cleanup could not join the pump"
        out.deinit()
    print("PASS:", case)


run(sys.argv[1])
