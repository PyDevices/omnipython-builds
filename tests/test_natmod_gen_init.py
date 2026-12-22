# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check the binding-table generator against the C preprocessor."""

from pathlib import Path
import subprocess
import unittest

from natmod.gen_init import generate


BINDING = r"""
static MP_DEFINE_CONST_STATICMETHOD_OBJ(make_obj, MP_ROM_PTR(&make_fun));
static const mp_rom_map_elem_t demo_locals_table[] = {
    #if FEATURE
    { MP_ROM_QSTR(MP_QSTR_make), MP_ROM_PTR(&make_obj) },
        #ifndef INNER
        { MP_ROM_QSTR(MP_QSTR_fallback), MP_ROM_INT(2) },
        #elif INNER > 1
        { MP_ROM_QSTR(MP_QSTR_big), MP_ROM_INT(3) },
        #endif
    #else
    { MP_ROM_QSTR(MP_QSTR_small), MP_ROM_INT(4) },
    #endif
    { MP_ROM_QSTR(MP_QSTR_tail), MP_ROM_INT(5) },
};
static MP_DEFINE_CONST_DICT(demo_locals, demo_locals_table);
MP_DEFINE_CONST_OBJ_TYPE(mp_type_demo, MP_QSTR_Demo, MP_TYPE_FLAG_NONE,
    locals_dict, &demo_locals
);
const MP_DEFINE_STR_OBJ(demo_revision_obj, DEMO_REVISION);
#define DEMO_METADATA \
    { MP_ROM_QSTR(MP_QSTR___revision__), MP_ROM_PTR(&demo_revision_obj) }
static const mp_rom_map_elem_t demo_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_demo) },
    DEMO_METADATA,
};
"""


class BindingTableTests(unittest.TestCase):
    """Check that emitted C retains binding names, counts and conditions."""

    def test_nested_conditions_select_values_and_count(self) -> None:
        source = generate(BINDING, "demo_module_globals_table", "native_type_")
        cases = [
            (["-DFEATURE=0"], ["small", "tail"]),
            (["-DFEATURE=1"], ["make", "fallback", "tail"]),
            (["-DFEATURE=1", "-DINNER=1"], ["make", "tail"]),
            (["-DFEATURE=1", "-DINNER=2"], ["make", "big", "tail"]),
        ]
        for flags, names in cases:
            with self.subTest(flags=flags):
                active = subprocess.run(
                    ["cc", "-E", "-P", "-x", "c", *flags, "-"],
                    input=source, capture_output=True, text=True, check=True, timeout=10,
                ).stdout
                for name in ("make", "fallback", "big", "small", "tail"):
                    self.assertEqual(f"MP_OBJ_NEW_QSTR(MP_QSTR_{name})" in active, name in names)
                count = active.split("demo_locals_table_count = 0", 1)[1].split("};", 1)[0]
                self.assertEqual(count.count("+ 1"), len(names))

        self.assertIn("mp_obj_full_type_t native_type_demo;", source)
        self.assertIn("make_obj.fun = MP_OBJ_FROM_PTR(&make_fun);", source)
        self.assertIn("mp_obj_new_str(DEMO_REVISION, sizeof(DEMO_REVISION) - 1)", source)
        self.assertNotIn("mp_store_global(MP_QSTR___name__", source)

    def test_function_only_module(self) -> None:
        source = generate("""
static const mp_rom_map_elem_t demo_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_ping), MP_ROM_PTR(&ping_obj) },
};
""", "demo_module_globals_table", "")
        self.assertIn("mp_store_global(MP_QSTR_ping, MP_OBJ_FROM_PTR(&ping_obj));", source)

    def test_pixelops_hardware_branches(self) -> None:
        root = Path(__file__).resolve().parents[1]
        binding = (root / "modules/pixelops/src/mod_pixelops.c").read_text()
        source = generate(binding, "ppa_module_globals_table", "")
        for hardware, dynamic in ((1, 0), (0, 1)):
            with self.subTest(hardware=hardware, dynamic=dynamic):
                active = subprocess.run(
                    ["cc", "-E", "-P", "-x", "c", f"-DPPA_HW={hardware}",
                     f"-DMICROPY_ENABLE_DYNRUNTIME={dynamic}", "-"],
                    input=source, capture_output=True, text=True, check=True, timeout=10,
                ).stdout
                expected = "mp_const_true" if hardware else "mp_const_false"
                self.assertIn(f"mp_store_global(MP_QSTR_HARDWARE, {expected});", active)
                self.assertEqual(active.count("mp_store_global(MP_QSTR_HARDWARE,"), 1)
                self.assertEqual("mp_store_global(MP_QSTR__api," in active, not dynamic)

    def test_tsmux_c_api_is_firmware_only(self) -> None:
        root = Path(__file__).resolve().parents[1]
        binding = (root / "modules/tsmux/src/mod_tsmux.c").read_text()
        source = generate(binding, "tsmux_module_globals_table", "")
        for dynamic in (0, 1):
            with self.subTest(dynamic=dynamic):
                active = subprocess.run(
                    ["cc", "-E", "-P", "-x", "c", f"-DMICROPY_ENABLE_DYNRUNTIME={dynamic}", "-"],
                    input=source, capture_output=True, text=True, check=True, timeout=10,
                ).stdout
                self.assertEqual("mp_store_global(MP_QSTR__api," in active, not dynamic)
