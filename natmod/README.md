# Native MicroPython module builds

Use this kit to build a C module as a native `.mpy` for stock MicroPython
v1.29.0. It uses MicroPython's `dynruntime.mk` and emits native `.mpy` 6.3.

## Set up a module

Keep the source list and feature flags in your module's Makefile. Set `MPY_DIR`
to a checkout of MicroPython v1.29.0, set `ARCH` to your target, and include
`natmod/natmod.mk` from this repository. Install `pyelftools` and `ar` in the
Python environment used by Make.

For bindings shared with a firmware build, list the files the generator reads
in `NATMOD_BINDINGS` and set `NATMOD_BINDING_OBJ` to the object that includes
`natmod_init.c`. Guard the firmware's table definitions with
`#if !MICROPY_ENABLE_DYNRUNTIME` and put native feature settings in
`NATMOD_CONFIG`. The generated tables follow the compiler's feature settings,
including nested conditions. Use `NATMOD_GLOBALS` if your globals table is
named differently from `<module>_module_globals_table`. Include headers with
table fragments and any source with their string objects in `NATMOD_BINDINGS`.

`NATMOD_BINDINGS` does two jobs: the generator reads its tables from those
files, and the qstr scan reads their strings. A source the scan has to see
but whose tables the generator must not read, such as one with tables only a
firmware build uses, stays out of the list and gets its own line after the
include, as the [jpegio Makefile](https://github.com/PyDevices/jpegio/blob/v0.2.0/natmod/Makefile) does:

```make
$(CONFIG_H): ../src/jpegio_enc.c
```

The [jpegio Makefile](https://github.com/PyDevices/jpegio/blob/v0.2.0/natmod/Makefile) builds a native module
for x64, Xtensa Windowed, RV32IMC, ARMv6-M and ARMv7E-M with single-precision
floating point.

From a checkout of [jpegio](https://github.com/PyDevices/jpegio):

```sh
make -C natmod MPY_DIR=/path/to/micropython ARCH=x64
```

Set `NATMOD_LIBM=1` if your module needs math functions. For builds that patch
static tables at import, `NATMOD_PATCH_TABLES` in the C flags exposes qstrs and
type symbols to your builder. You can use `natmod_config.h` as its
`MP_CONFIGFILE`. Use `merge.ld` for the partial link and
`merge_again.ld` to append fixups after the first link. The relocation check in
`merge_link.py` can also run on that final object before `mpy_ld`.

## Add a module

Beside its Makefile, a native module needs these. [jpegio](https://github.com/PyDevices/jpegio),
[pixelops](https://github.com/PyDevices/pixelops) and
[tsmux](https://github.com/PyDevices/tsmux) are examples to copy from:

- A `natmod/.gitignore` with `build-*/`, `*.mpy`, `.mpy_ld_cache-*/` and
  `dist-*/`, so build output stays out of the tree.
- A `native_release` entry in the module's `package.json`, with `micropython`,
  `mpy`, `archs`, `asset` and `module`. The package index needs all five, and
  the workflow checks each built file's header against them.
- A "native .mpy" section in the module's README with the `make` command, an
  `ARCH`, chips and size table, the toolchain each `ARCH` needs, and the note
  that a package folder or `.py` of the same name wins over the `.mpy`.
- Two jobs in `.github/workflows/<module>.yml`: `natmod` builds every `ARCH`,
  and `attach` puts the files on a `<module>-vX.Y.Z` release. Say so in the
  comment at the top of the workflow. Add `natmod/**` to its `paths` so a
  kit change rebuilds it.
- When you publish a `<module>-vX.Y.Z` release, untick **Set as latest**, and
  say so in the README.

## Text and floats

The kit's `strlen`, `memcmp` and `memchr` in
[`natmod_libc.c`](natmod_libc.c) count and compare bytes, and
`mp_obj_str_get_data` returns a byte length. A one-character string such as
`"é"` is two bytes long. If your binding takes Unicode text, decode the UTF-8
yourself in the `MICROPY_ENABLE_DYNRUNTIME` branch, as `ttfio_codepoint` does
in [`mod_ttfio.c`](https://github.com/PyDevices/ttfio/blob/v0.2.0/src/mod_ttfio.c), and keep the firmware's
`utf8_get_char` in the other branch.

The RV32IMC build has no floating point unless the Makefile asks for it.
[`natmod_prefix.h`](natmod_prefix.h) routes `mp_obj_get_float` and
`mp_obj_new_float` through doubles on RISC-V once floats are on, so a binding
that takes or returns a float, like ttfio's `px`, needs floats turned on and
the compiler's conversion helpers linked in. Put this before the line that
includes `natmod.mk`:

```make
ifeq ($(ARCH),rv32imc)
MICROPY_FLOAT_IMPL = float
LINK_RUNTIME = 1
endif
```

Leave `LINK_RUNTIME` out if you set `NATMOD_LIBM = 1`, as ttfio does: that
links the helpers too.

To leave floats off, as gifio does, keep the value a Python float object and
let the interpreter do the arithmetic through `mp_binary_op`, converting only
the final result to an integer. `gifio_delay_cs` in
[`mod_gifio.c`](https://github.com/PyDevices/gifio/blob/v0.2.0/src/mod_gifio.c) shows how.

## Traps

Native modules fail in ways a firmware build doesn't. These are grouped by
when you meet them.

### At build time

**A qstr isn't a constant.** In a native module `MP_QSTR_name` reads a table
the loader fills in at import, so it can't sit in a static initializer: the
compiler stops with `initializer element is not constant`. Build argument and
field tables as locals instead of `static`. [`mod_qrio.c`](https://github.com/PyDevices/qrio/blob/v0.2.0/src/mod_qrio.c)
does it with one macro that is `const` in a native build and `static const`
in firmware. For `mp_rom_map_elem_t` tables, [`gen_init.py`](gen_init.py)
writes the import-time code for you.

**`mpy_ld` finds qstrs by reading text.** It matches the literal `MP_QSTR_`
followed by a name on each line of the files it scans (your `SRC`,
`NATMOD_BINDINGS` and the kit's headers), comments included. A name made by
token pasting, such as `MP_QSTR_##name`, or by a macro that defines a type
never shows up, and the compiler reports the qstr as undeclared. Write each
such name out literally once in a scanned file, in a comment if you like.

**Link the math you call.** On x64 the kit's math library is MicroPython's
double-precision `lib/libm_dbl` plus single-precision wrappers
([`natmod_libm.c`](natmod_libm.c)). It has no `nearbyintf`, though MicroPython
supplies one in `lib/libm/nearbyintf.c`, so a call to it fails at link with
`undefined symbol: nearbyintf`. Add that file to `SRC` on x64, as the
[qrio Makefile](https://github.com/PyDevices/qrio/blob/v0.2.0/natmod/Makefile) does.

**`NATMOD_CONFIG` is read before the kit's prefix.** `natmod.mk` forces each
file in `NATMOD_CONFIG` with `-include`, ahead of
[`natmod_prefix.h`](natmod_prefix.h). On windowed Xtensa the prefix selects
the setjmp-based `nlr_buf_t`, but `py/nlr.h` fixes that layout the first time
anything includes it. A config header that includes `py/nlr.h` first gets the
other layout, and the build stops with `has no member named 'jmpbuf'`. Define
the setjmp macro at the top of the header, as
[`natmod_config.h`](natmod_config.h) does, or keep `py/` headers out of it:

```c
#ifdef __XTENSA_WINDOWED_ABI__
#define MICROPY_NLR_SETJMP (1)
#endif
#include "py/nlr.h"
```

### At link time

**Mutable state must be a global in BSS.** `mpy_ld` can't load a `.data`
section (`.data non-empty`) and can't point code at a `static` BSS variable
(`fixed relocation to bss (bss variables can't be static)`). Declare the
storage without `static` and without an initializer, so it's zeroed at load
and reached through the GOT, and set any pointer or non-zero value in
`mpy_init`. Prefix the names with your module's, since they're global:

```c
int mymod_counts[4];        // not static, not initialized: zeroed at load
int *mymod_current;         // not "static int *cur = counts;"

mp_obj_t mpy_init(mp_obj_fun_bc_t *self, size_t n_args, size_t n_kw, mp_obj_t *args) {
    mymod_current = mymod_counts;
    // ...
}
```

### At load time

**Nothing checks the object representation.** The `.mpy` header doesn't
record it, and every file the kit builds is for representation A. Firmware
built for another one has no way to refuse the file, and it can load it and
misread objects. The Arduino Giga, Portenta H7, Nicla Vision and Opta, the
OpenMV N6 and AE3, and the Unix `longlong` variant all use C. The release evidence
writes the representation a file was built for into its `.json`, but the
loader never looks at it. Have `mpy_init` check, as
[`qrio_natmod.c`](https://github.com/PyDevices/qrio/blob/v0.2.0/natmod/qrio_natmod.c) does, and raise
`ImportError`.

**`ARCH` isn't the whole answer.** Check the chip, the firmware's float ABI
and the object representation:

| `ARCH` | Loads on | Doesn't |
|---|---|---|
| `x64` | Unix port on x86-64 | the `longlong` build (representation C) |
| `armv6m` | Cortex-M0 boards such as RP2040 | |
| `armv7emsp` | Arm firmware built `-mfloat-abi=hard`: STM32 boards with an FPU, and RP2350 firmware that has MicroPython commit `7dea2c1e` | RP2350 firmware before it, v1.29.0 included |
| `xtensawin` | ESP32, ESP32-S3 | ESP32-S2, if the file has float code |
| `rv32imc` | ESP32-C3, ESP32-C6, ESP32-P4 | |

Stock RP2350 Arm firmware before that commit is built `-mfloat-abi=softfp`,
which passes float arguments in integer registers. An `armv7emsp` file takes
them from float registers, so float code in it can't work there. A
`xtensawin` file with float code uses the ESP32's FPU instructions (`lsi`
and the like), which the ESP32-S2 doesn't have, so it can't run there. Each
module's README says which of these it has run on.

**A native object can outlive its module.** Native code reads its qstrs
through a table that belongs to the module's load context. Pop the module
from `sys.modules` and collect, and the context is freed while a decoder or
other object you handed out still calls into your code. Its attribute lookups
then fail (`'QRDecoder' object has no attribute 'width'`). Keep the table
pointer in BSS, which stays rooted, as `qrio_native_qstrs` does in
[`qrio_natmod.c`](https://github.com/PyDevices/qrio/blob/v0.2.0/natmod/qrio_natmod.c), and test it the way
`t_outlives_module` does in [`test_qrio.py`](https://github.com/PyDevices/qrio/blob/v0.2.0/tests/test_qrio.py):

```c
const uint16_t *volatile mymod_native_qstrs;   // a global in BSS, so rooted

mp_obj_t mpy_init(mp_obj_fun_bc_t *self, size_t n_args, size_t n_kw, mp_obj_t *args) {
    mymod_native_qstrs = mp_native_qstr_table;
    // ...
}
```

### At run time

**A caller's globals can shadow builtins.** Upstream's `dynruntime.h` finds
exception types and `int`, `bytes` and the rest with `mp_load_global`, and
that runs in the globals of whoever called your function. A module that wrote
`float = int` or `TypeError = ValueError` changed what a native method raised
or computed. [`natmod_shims.h`](natmod_shims.h) looks `MemoryError`,
`ImportError`, `ZeroDivisionError`, `float`, `slice`, `staticmethod` and the
other types up in the `builtins` module, which it loads once and keeps in
BSS. A call you write as `mp_load_global(MP_QSTR_name)` is still shadowable.

**Inline helpers bind their lookups early.** `dynruntime.h` expands its
macros where it defines each inline helper, so redefining `m_malloc_fail`
later doesn't reach the allocators, and `mp_obj_len`, `mp_obj_get_array` and
`mp_raise_OSError` have their own lookups. The kit redefines those helpers
themselves. If you call another one that raises, check whether it needs the
same.

Test every path that can raise or build an exception, helpers included.
Rebind the builtin in the module that calls your native method and call the
method from there. A callback defined in another module sees that module's
globals and hides the bug. [`t_shadowed_builtins`](https://github.com/PyDevices/qrio/blob/v0.2.0/tests/test_qrio.py)
and `test_shadowed_float` in
[`test_pymunk.py`](https://github.com/PyDevices/pymunk/blob/v0.2.0/tests/test_pymunk.py) show the pattern.

**There's no finaliser allocator.** A native module can't allocate with a
finaliser, so nothing runs when the collector frees your object. Memory from
`m_malloc` goes back with it, but a lock, a flag or a handle held elsewhere
doesn't. Give the type a `deinit()` that is safe to call twice.

**Test a retry after the heap runs out.** When you port an engine that
allocates through libc-style calls, fail each allocation in turn, catch the
`MemoryError`, and run the same operation again. An operation that takes a
lock before it allocates leaves it held when the allocation raises:
pymunk's `Space.step()` did, and refused every later call.
[`test_pymunk_pressure.py`](https://github.com/PyDevices/pymunk/blob/v0.2.0/tests/test_pymunk_pressure.py)
fails each allocation of each operation in turn and checks the space still
works.

**Give big test suites a bigger heap.** Run the qrio suite on stock Unix
MicroPython with `-X heapsize=16M`, as its workflow does. At the default
heap, its own large test pictures fail with `MemoryError: memory allocation
failed, allocating 937025 bytes`.

## Pin the kit from another repository

Record this repository's URL and the full commit SHA in your
`DEPENDENCIES.lock`. Check out that commit in your build and include its
`natmod/natmod.mk`. Keep the kit pin and the MicroPython pin together so both
the local build and CI use the same inputs.

## Release evidence

Build a release asset and its `.json` evidence together with, from a jpegio
checkout:

```sh
make -C natmod MPY_DIR=/path/to/micropython ARCH=x64 \
  natmod-evidence NATMOD_ASSET=/path/to/dist/jpegio-x64.mpy
```

The target cleans and rebuilds the module, then checks the object representation
with the binding's compiler flags. It writes the asset's basename, SHA-256 and
object representation to `jpegio-x64.mpy.json`. Set `NATMOD_BINDING_OBJ` to the
binding object; its C source must have the same basename.
