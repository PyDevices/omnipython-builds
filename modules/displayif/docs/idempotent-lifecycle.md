# Idempotent init / deinit — displayif contract

**Audience:** Anyone changing host-owning displayif backends.  
**Module:** [`modules/displayif`](..) in omnipython-builds (the standalone repository is archived).
**Companions:** [port-matrix.md](port-matrix.md), [soft-reset-and-bring-up.md](soft-reset-and-bring-up.md), [README.md](../README.md).
**Related OmniPython package:** `displaydev` expects idempotent `deinit()` — native modules must match.

**Status (2026-07):** Implemented for all real backends listed below. Soft-reset + reconstruct is the acceptance test. This doc is the **contract and inventory**, not a todo brief.

---

## Goal

Every displayif bus / framebuffer / panel constructor is **idempotent** with respect to host hardware state, and **complete, idempotent teardown** runs on:

1. Explicit `deinit()` (preferred public API)
2. `__del__` / finalizer (best-effort; must not crash if already deinited)
3. **MicroPython soft reset** (required — see why below)

A board may soft-reset (or mcuctl connect / Run, which soft-resets) and then construct the same interface again **without hard reset** and without ESP-IDF / SDK “resource already taken” failures.

### Motivating failure (ESP32-P4 MIPI DSI) — fixed

Symptom after successful first `mipidsi.Bus` + `mipidsi.Display`, then soft reset + re-import `board_config`:

```text
E (…) intr_alloc: No free interrupt inputs for DSI_BRIDGE interrupt (flags 0xE)
E (…) lcd.dsi: esp_lcd_new_panel_dpi(…): allocate DSI Bridge interrupt failed
OSError: ESP-IDF error 261 (ESP_ERR_NOT_FOUND)
```

**Cause:** soft reset clears the Python heap; it does **not** release ESP-IDF DSI/DPI interrupt allocations. Without host teardown, a second ctor fails.

**Fix:** `src/ports/esp32/mod_mipidsi.c` keeps the bus, panel, LDO and framebuffer handles in the `Bus` and `Display` objects, holds the live `Bus` in a root pointer, and uses the same teardown from `deinit`, the bus's finaliser and the next constructor (`esp_lcd_del_*`, LDO release, `heap_caps_free`). See [soft-reset-and-bring-up.md](soft-reset-and-bring-up.md).

The same class of bug applies to every accelerated bus that owns DMA, IRQs, PIO SMs, FlexIO, eLCDIF, RGB panel handles, etc. — including **`dotclockframebuffer.DotClockFramebuffer`** on ESP32-S3 (Qualia).

---

## Terminology

| Term | Meaning |
|------|---------|
| **Idempotent** | Calling `Ctor()` / `deinit()` again is safe: tear down previous host resources then recreate (or no-op if already clean). Second `deinit()` is a no-op. |
| **Reentrant** | Safe if entered while already on the call stack. **Not** the goal here. |

Do **not** paper over missing teardown with “only init once” board_config special cases or “require hard reset” docs. Fix the native lifecycle.

---

## Why soft reset matters

Tools such as **mcuctl** (and Thonny-style workflows) soft-reset into a clean heap **without** running `main.py`, then the user imports `board_config` or runs a script that constructs displays again.

| Layer | Soft reset behavior |
|-------|---------------------|
| MicroPython heap | Swept: every object's finaliser runs, then the memory is freed |
| ESP-IDF / NXP SDK / PIO / DMA | **Still live** unless C code tears them down |

So each module that owns host resources does what MicroPython's own modules do
(`machine.I2S`, for one): the object holding the hardware is allocated with a
finaliser, and a root pointer holds that object.

- **The root pointer** keeps the object alive while the hardware runs, even when
  your program has dropped its last reference to it. Without it, an ordinary
  `gc.collect()` would blank the panel.
- **The finaliser** runs at soft reset, when the port calls `gc_sweep_all()`.
  That runs every finaliser in the heap before it frees any memory, so each one
  can still read its own object and anything that object points to.

Nothing is patched or wrapped, so the modules build into an unmodified
MicroPython. The build must have `MICROPY_ENABLE_FINALISER`, as every port with
a display does; displayif stops the compile without it.

---

## Modules and ports

A module is in the firmware only where its hardware is: `import mipidsi` fails on
a chip with no DSI host.

| Module | Python import | Real implementations | `displaydev` backend |
|--------|---------------|----------------------|-------------------|
| `spibus` | `spibus` | [`src/ports/common/spi/mod_spibus.c`](../src/ports/common/spi/mod_spibus.c) | BusDisplay |
| `i2cbus` | `i2cbus` | [`src/ports/common/i2c/mod_i2cbus.c`](../src/ports/common/i2c/mod_i2cbus.c) | BusDisplay |
| `i80bus` | `i80bus` | [`src/ports/esp32/mod_i80bus.c`](../src/ports/esp32/mod_i80bus.c), [`src/ports/rp2/mod_i80bus.c`](../src/ports/rp2/mod_i80bus.c), [`src/ports/mimxrt/mod_i80bus.c`](../src/ports/mimxrt/mod_i80bus.c), [`src/ports/samd/mod_i80bus.c`](../src/ports/samd/mod_i80bus.c) (+ `src/ports/common/i80bus/`) | BusDisplay |
| `dotclockframebuffer` | `dotclockframebuffer` | [`src/ports/esp32/mod_dotclockframebuffer.c`](../src/ports/esp32/mod_dotclockframebuffer.c), [`src/ports/mimxrt/mod_dotclockframebuffer_elcdif.c`](../src/ports/mimxrt/mod_dotclockframebuffer_elcdif.c) | FBDisplay |
| `mipidsi` | `mipidsi` | [`src/ports/esp32/mod_mipidsi.c`](../src/ports/esp32/mod_mipidsi.c), [`src/ports/mimxrt/mod_mipidsi.c`](../src/ports/mimxrt/mod_mipidsi.c) (+ `mimxrt1176_dsi_display.*`), [`src/ports/stm32/mod_mipidsi.c`](../src/ports/stm32/mod_mipidsi.c) | FBDisplay |
| `rgbmatrix` | `rgbmatrix` | [`src/ports/common/rgbmatrix/mod_rgbmatrix.c`](../src/ports/common/rgbmatrix/mod_rgbmatrix.c) (+ per-port `rgbmatrix_pm.c`) | FBDisplay |

**Out of scope:** MCU CircuitPython bindings (stock CP display stack); changing omnipython board configs to avoid re-init. Desktop `_sdl2` is the CP exception (unix).

---

## Inventory (implemented)

Verify with grep if unsure (`MP_REGISTER_ROOT_POINTER`, `mp_obj_malloc_with_finaliser`).

| Module / port | `deinit()` | Finaliser | Rooted while live | Notes |
|---------------|------------|-----------|-----------------|-------|
| `spibus` (common) | yes | yes | yes | Deinits the `machine.SPI` it made |
| `spibus` esp32 | yes | yes | yes | esp_lcd panel IO, DMA buffers |
| `i2cbus` (common) | yes | no | no (`machine.I2C` owns the bus) | Nothing to tear down |
| `i80bus` esp32/rp2/mimxrt | yes | yes | yes | |
| `i80bus` samd | yes | no | no (GPIO only) | Nothing to tear down |
| `dotclockframebuffer` esp32 | yes | yes | yes | Panel and its framebuffers |
| `dotclockframebuffer` mimxrt eLCDIF | yes | yes | yes | Stops eLCDIF; the GC framebuffer goes with the heap |
| `mipidsi` esp32/mimxrt/stm32 | Bus + Display | yes | yes (the Bus, which holds its Display) | The display always stops before the bus, whichever goes first |
| `rgbmatrix` | yes | yes | yes (Protomatter) | Stops the Protomatter timer |
| `_sdl2` desktop | via `SDL_Quit` | a guard object | yes | Stops SDL timers, then `SDL_Quit`; also at process exit, see below |

No one finaliser depends on another, because they run in heap order, not in
the order the objects were made. Two other things to know:

- **LVGL** keeps its state in the GC heap. A finaliser of its own, in
  [omnipython-lvgl](https://github.com/PyDevices/omnipython-lvgl), forgets that
  state as the heap goes, so the next `lv.init()` starts afresh. displayif knows
  nothing about it.
- **The unix and windows ports** sweep the heap at exit only in a coverage build,
  so `_sdl2` also registers its teardown with `atexit()`. Whichever comes first
  does the work and the other finds nothing left.

---

## Required contract (all interfaces)

### Public Python API

For each constructible type that owns host resources (`Bus`, `Display`, `dotclockframebuffer.DotClockFramebuffer`, `Framebuffer`, `I80Bus`, matrix objects, etc.):

```python
obj.deinit()   # idempotent; safe if never fully constructed / already deinited
```

Also keep `__del__` that calls the same internal teardown (never raises into GC).

Pattern:

- Internal `foo_deinit_internal(self)` clears handles and sets a `deinited` / NULL-handle flag.
- `deinit()` and `__del__` both call it.
- Constructors call global/singleton teardown for that hardware unit **before** allocating (**tear down + recreate** — matches board_config re-import).

### Idempotent constructor

Second `Bus(...)` / `Display(...)` / `dotclockframebuffer.DotClockFramebuffer(...)` on the same hardware unit must not fail with “no interrupt” / “resource busy”:

1. If the module's root pointer holds an object, tear that object down.
2. Then create fresh.

### Soft reset

The object that owns the hardware must be swept at soft reset, and only then:

1. Allocate it with `mp_obj_malloc_with_finaliser()` and clear the fields
   after `base`. A finaliser can run on an object whose constructor raised half
   way.
2. Store it in its `MP_REGISTER_ROOT_POINTER()` **before** touching the hardware.
3. In the teardown, return at once if the object's `deinited` flag is set, and
   set it first otherwise. A constructor tears down the object it replaces, so
   the old object's flag is set before a new one owns the hardware, and its
   finaliser then does nothing.
4. Clear the root pointer at the end of the teardown, if it still holds this
   object. A soft reset frees the heap
   but leaves root pointers as they were, so one left set points at freed memory
   in the next session.

A finaliser runs with the GC locked. The teardown can't allocate, raise for
control flow or run Python code; freeing is fine. It may call a native method
that doesn't allocate: `spibus` calls `deinit()` on the `machine.SPI` it made.

### What “complete teardown” means

Free or stop, as applicable:

- Panel / panel IO / DPI / DBI handles  
- DSI / LCD / RGB buses  
- DMA channels, GPTIMER, RMT, LEDC  
- PIO state machines  
- FlexIO / eLCDIF / LCDIFv2  
- IRQs / interrupt allocations  
- Framebuffer heap (`SPIRAM` / `aligned_alloc` / panel-owned FB) when owned by the module  
- Regulator / LDO channels acquired for PHY  
- GPIO exclusive configs if the module claimed them  

After teardown, a subsequent constructor must behave like first boot (aside from panel power-on timing).

---

## Acceptance criteria

For **each** real module/port above:

1. **Cold start:** construct once — works.  
2. **Explicit deinit + reconstruct:** `obj.deinit();` then construct again with same args — succeeds.  
3. **Double deinit:** `obj.deinit(); obj.deinit();` — no crash / no exception.  
4. **Soft reset + reconstruct:** construct → soft-reset → construct again — **succeeds without hard reset**.  
5. **Import board_config twice across soft reset** — no `ESP_ERR_NOT_FOUND` / interrupt failure (proven on ESP32-P4 `mipidsi` and Qualia `dotclockframebuffer.DotClockFramebuffer`).  
6. `import` fails on a board without the hardware.  
7. No silent “ignore error and continue” that leaves hardware half-initialized.  
8. Tests: [`tests/test_lifecycle_api.py`](../tests/test_lifecycle_api.py) (import-only); hardware soft-reset smoke documented in [`tools/README.md`](../tools/README.md) / [soft-reset-and-bring-up.md](soft-reset-and-bring-up.md).

---

## Engineering standards

- **Fix the root cause** in displayif — do not require hard reset, and do not special-case board_configs to avoid second init.  
- Prefer one clear teardown path used by `deinit`, `__del__`, soft-reset, and idempotent ctor.  
- Match naming: expose **both** `deinit` and `__del__`.  
- Don't patch `micropython/` or wrap its functions at link time: a finaliser and a root pointer do the job.

---

## Key files

```
src/ports/esp32/mod_mipidsi.c                 # P4 reference bring-up
src/ports/esp32/mod_dotclockframebuffer.c     # Qualia; Python dotclockframebuffer.DotClockFramebuffer
src/ports/mimxrt/mod_mipidsi.c
src/ports/stm32/mod_mipidsi.c
src/ports/mimxrt/mimxrt1176_dsi_display.c
src/ports/mimxrt/mod_dotclockframebuffer_elcdif.c
src/ports/esp32/mod_i80bus.c
src/ports/rp2/mod_i80bus.c
src/ports/common/rgbmatrix/mod_rgbmatrix.c
tests/test_lifecycle_api.py
```

Build via sibling MicroPython + `USER_C_MODULES` (see README). See the [org's optional aggregator workspace](https://github.com/PyDevices/cmods) for an easier way to build this repo with other user C modules.

---

## Non-goals

- Making display drivers “reentrant” for nested IRQ callbacks.  
- Changing LVGL / application logic except where a tiny `display.deinit()` call helps symmetry (prefer native soft-reset so apps need not change).
- Supporting concurrent two displays on one DSI/RGB host unless hardware truly allows it — singleton-per-unit is fine.
