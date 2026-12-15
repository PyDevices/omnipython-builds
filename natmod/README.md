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

## Pin the kit from another repository

Record this repository's URL and the full commit SHA in your
`DEPENDENCIES.lock`. Check out that commit in your build and include its
`natmod/natmod.mk`. Keep the kit pin and the MicroPython pin together so both
the local build and CI use the same inputs.
