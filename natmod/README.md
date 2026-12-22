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
include, as the [jpegio Makefile](../modules/jpegio/natmod/Makefile) does:

```make
$(CONFIG_H): ../src/jpegio_enc.c
```

The [pngio Makefile](../modules/pngio/natmod/Makefile) builds a native module
for x64, Xtensa Windowed, RV32IMC, ARMv6-M and ARMv7E-M with single-precision
floating point.

```sh
make -C modules/pngio/natmod MPY_DIR=/path/to/micropython ARCH=x64
```

Set `NATMOD_LIBM=1` if your module needs math functions. For builds that patch
static tables at import, `NATMOD_PATCH_TABLES` in the C flags exposes qstrs and
type symbols to your builder. You can use `natmod_config.h` as its
`MP_CONFIGFILE`. Use `merge.ld` for the partial link and
`merge_again.ld` to append fixups after the first link. The relocation check in
`merge_link.py` can also run on that final object before `mpy_ld`.

## Add a module

Beside its Makefile, a native module needs these. [gifio](../modules/gifio),
[pngio](../modules/pngio) and [ttfio](../modules/ttfio) are examples to copy
from:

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
in [`mod_ttfio.c`](../modules/ttfio/src/mod_ttfio.c), and keep the firmware's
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
[`mod_gifio.c`](../modules/gifio/src/mod_gifio.c) shows how.

## Pin the kit from another repository

Record this repository's URL and the full commit SHA in your
`DEPENDENCIES.lock`. Check out that commit in your build and include its
`natmod/natmod.mk`. Keep the kit pin and the MicroPython pin together so both
the local build and CI use the same inputs.

## Release evidence

Build a release asset and its `.json` evidence together with:

```sh
make -C modules/pngio/natmod MPY_DIR=/path/to/micropython ARCH=x64 \
  natmod-evidence NATMOD_ASSET=/path/to/dist/pngio-x64.mpy
```

The target cleans and rebuilds the module, then checks the object representation
with the binding's compiler flags. It writes the asset's basename, SHA-256 and
object representation to `pngio-x64.mpy.json`. Set `NATMOD_BINDING_OBJ` to the
binding object; its C source must have the same basename.
