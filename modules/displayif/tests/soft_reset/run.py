# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Teardown at soft reset, on a desktop: each driver lets go exactly once.

A soft reset on a board ends with ``gc_sweep_all()``, which runs every
finaliser and then frees the heap. MicroPython's unix port does the same at
exit in its coverage build, so this builds one from an unpatched MicroPython
with displayif, the portable ``spibus`` and a probe in it, and runs short
programs under it:

    python3 run.py ~/src/micropython            # build, then test
    python3 run.py ~/src/micropython --no-build

``spibus`` talks to a ``machine`` module made up here, whose SPI says when it is
released and when its own finaliser runs. ``_sdl2`` runs on SDL's dummy video driver, with
``SDL_Quit()`` counted through ``LD_PRELOAD``.
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DISPLAYIF = HERE.parents[1]

MACHINE = """
import sys, gc
import _teardown_probe
_teardown_probe.watch()

class Pin:
    OUT = 1
    IN = 0
    fail = None
    def __init__(self, n, mode=0, value=0):
        if n == Pin.fail:
            raise ValueError("no such pin")
    def value(self, v=None):
        pass
    def __call__(self, v=None):
        pass

class SPI:
    # Hands the driver the probe's SPI: one made earlier, or a new one.
    LSB = 0
    MSB = 1
    ready = []
    def __new__(cls, *args, **kwargs):
        return cls.ready.pop() if cls.ready else _teardown_probe.SPI()

class machine:
    pass
machine.Pin = Pin
machine.SPI = SPI
sys.modules["machine"] = machine
import spibus

def bus(**kwargs):
    return spibus.SPIBus(id=1, sck=1, mosi=2, miso=3, command=4, chip_select=5, **kwargs)
"""

# Name, program, the lines it must print before the probe's report. "finalised"
# lines are the SPI object's own finaliser, and their place shows the order.
CASES = [
    ("a live bus is released at the sweep, before its SPI object", MACHINE + """
b = bus()
b.send(0x2C, b"1234")
print("end")
""", ["end", "released A", "finalised A"]),
    ("a bus the program dropped survives a collection", MACHINE + """
bus()
for i in range(50):
    [0] * 50
gc.collect()
gc.collect()
print("end")
""", ["end", "released A", "finalised A"]),
    ("deinit releases it, and the sweep does nothing more", MACHINE + """
b = bus()
b.deinit()
b.deinit()
print("end")
""", ["released A", "end", "finalised A"]),
    ("a new bus releases the old one first", MACHINE + """
b = bus()
c = bus()
print("end")
""", ["released A", "end", "finalised A", "released B", "finalised B"]),
    ("deinit of a replaced bus leaves the new one alone", MACHINE + """
b = bus()
c = bus()
b.deinit()
c.send(0x2C, b"1234")
print("end")
""", ["released A", "end", "finalised A", "released B", "finalised B"]),
    ("a constructor that raised half way is cleaned up", MACHINE + """
Pin.fail = 4
try:
    bus()
except ValueError:
    print("raised")
print("end")
""", ["raised", "end", "released A", "finalised A"]),
    ("a bus outlives the finaliser of its SPI object", MACHINE + """
# Made before the bus, so it sits lower in the heap and is swept first.
SPI.ready.append(_teardown_probe.SPI())
b = bus()
print("end")
""", ["end", "finalised A", "released A"]),
]

SDL = """
import _teardown_probe
_teardown_probe.watch()
import _sdl2
_sdl2.SDL_Init(0x20)
"""

SDL_CASES = [
    ("SDL quits once at the sweep", SDL + 'print("end")\n', ["end", "SDL_Quit"]),
    ("SDL_Quit in the program leaves nothing for the sweep", SDL + """
_sdl2.SDL_Quit()
print("end")
""", ["SDL_Quit", "end"]),
]

COUNT_QUIT = """
#define _GNU_SOURCE
#include <dlfcn.h>
#include <unistd.h>
void SDL_Quit(void) {
    (void)!write(1, "SDL_Quit\\n", 9);
    ((void (*)(void))dlsym(RTLD_NEXT, "SDL_Quit"))();
}
"""


def build(micropython, work, jobs):
    """Build the coverage variant with displayif and the test module."""
    modules = work / "modules"
    modules.mkdir(exist_ok=True)
    for name, target in (("displayif", DISPLAYIF), ("soft_reset", HERE)):
        if not (modules / name).is_symlink():
            (modules / name).symlink_to(target)
    subprocess.run(["make", "-C", str(micropython / "mpy-cross"), "-j%d" % jobs], check=True)
    # DEBUG=1 is the variant's own default: it builds in MicroPython's asserts.
    subprocess.run(
        ["make", "-C", str(micropython / "ports/unix"), "-j%d" % jobs, "VARIANT=coverage",
         "BUILD=%s" % (work / "build"), "USER_C_MODULES=%s" % modules, "MICROPY_PY_FFI=0"],
        check=True)


def run(binary, program, env):
    """The program's output lines, from its own first print on."""
    result = subprocess.run([str(binary), "-X", "heapsize=4M", "-c", program], env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    lines = [line for line in result.stdout.splitlines() if not line.startswith(("SPIBus load", "libgcov"))]
    return result.returncode, lines


def main():
    """Build if asked to, run every case, and return how many failed."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("micropython", type=Path, help="a MicroPython checkout with its unix submodules")
    ap.add_argument("--work", type=Path, default=Path(tempfile.gettempdir()) / "displayif-soft-reset",
                    help="where to build")
    ap.add_argument("--no-build", action="store_true", help="use the last build")
    ap.add_argument("-j", type=int, default=4, help="make jobs")
    args = ap.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if not args.no_build:
        build(args.micropython.resolve(), work, args.j)
    shim = work / "count_quit.so"
    subprocess.run(["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(shim), "-ldl"],
                   input=COUNT_QUIT, text=True, check=True)

    failed = 0
    for cases, extra in ((CASES, {}), (SDL_CASES, {"LD_PRELOAD": str(shim), "SDL_VIDEODRIVER": "dummy"})):
        for name, program, want in cases:
            want = want + ["roots left: spibus=0 sdl2=0"]
            code, got = run(work / "build/micropython", program, {**os.environ, **extra})
            ok = code == 0 and got == want
            failed += not ok
            print("%s  %s" % ("PASS" if ok else "FAIL", name))
            if not ok:
                print("      exit %d\n      want %s\n      got  %s" % (code, want, got))
    print("%d failed" % failed)
    return failed


if __name__ == "__main__":
    sys.exit(main() != 0)
