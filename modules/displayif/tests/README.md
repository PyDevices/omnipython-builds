# displayif unit tests

| Script | Notes |
|--------|-------|
| `test_lifecycle_api.py` | Import-only: types expose `deinit` / `__del__`. Hardware soft-reset / idempotent ctor needs a board — contract in [`docs/idempotent-lifecycle.md`](../docs/idempotent-lifecycle.md); P4 `mipidsi` + Qualia `dotclockframebuffer.DotClockFramebuffer` bring-up in [`docs/soft-reset-and-bring-up.md`](../docs/soft-reset-and-bring-up.md). |
| [`soft_reset/run.py`](soft_reset/run.py) | Builds MicroPython's unix coverage variant from a checkout you name, and checks that `spibus` and `_sdl2` release what they hold exactly once when the heap is swept, whichever finaliser runs first. Needs SDL2's headers. |

Hardware smoke scripts live under [`tools/`](../tools/) (see [`tools/README.md`](../tools/README.md)).
