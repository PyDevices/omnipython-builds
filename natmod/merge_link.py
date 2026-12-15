# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Merge native objects, then pass the result to MicroPython's mpy_ld.

Xtensa's mpy_ld keys GOT entries by section name and offset. Merging before
it runs gives each of those names a single meaning, even with several inputs.
The partial link also drops sections unreachable from mpy_init.
"""

import subprocess
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile

MERGE_SCRIPT = Path(__file__).with_name("merge.ld")


def check_relocations(path: Path) -> None:
    """Reject fixed RISC-V addresses and normalize Xtensa literal references."""
    with path.open("rb") as file:
        elf = ELFFile(file)
        symbols = elf.get_section_by_name(".symtab")
        machine = elf["e_machine"]
        if machine == "EM_RISCV":
            relocs = elf.get_section_by_name(".rela.text")
            for reloc in relocs.iter_relocations() if relocs is not None else ():
                if reloc["r_info_type"] == 26:  # R_RISCV_HI20
                    symbol = symbols.get_symbol(reloc["r_info_sym"])
                    raise ValueError(f"code at {reloc['r_offset']:#x} needs {symbol.name} at a fixed address")
        if machine != "EM_XTENSA":
            return

        literal = elf.get_section_by_name(".literal")
        relocs = elf.get_section_by_name(".rela.literal")
        if literal is None or relocs is None:
            return
        sections = {symbol["st_shndx"]: i for i, symbol in enumerate(symbols.iter_symbols())
                    if symbol["st_info"]["type"] == "STT_SECTION"}
        data = bytearray(path.read_bytes())
        for i, reloc in enumerate(relocs.iter_relocations()):
            at = literal["sh_offset"] + reloc["r_offset"]
            offset = int.from_bytes(data[at:at + 4], "little")
            symbol = symbols.get_symbol(reloc["r_info_sym"])
            if offset and symbol["st_info"]["type"] != "STT_SECTION":
                # Count from the start of the section so mpy_ld can use the
                # pointer even when it points part-way into a global table.
                section = sections.get(symbol["st_shndx"])
                if section is None:
                    raise ValueError(f"literal at {reloc['r_offset']:#x} needs a section for {symbol.name}")
                data[at:at + 4] = (offset + symbol["st_value"]).to_bytes(4, "little")
                info = section << 8 | reloc["r_info_type"]
                entry = relocs["sh_offset"] + i * relocs["sh_entsize"]
                data[entry + 4:entry + 8] = info.to_bytes(4, "little")
    path.write_bytes(data)


def main(argv: list[str]) -> int:
    """Pass qstr scans through and merge object inputs before a native link."""
    ld, strip, mpy_ld, *args = argv
    merge_libraries = args[0] == "--merge-libraries"
    if merge_libraries:
        args.pop(0)
    if "--preprocess" in args:
        return subprocess.run([sys.executable, mpy_ld, *args]).returncode

    arch = args[args.index("--arch") + 1]
    merged = Path(args[args.index("-o") + 1]).with_suffix(".merged.o")
    flags = ["-m", "elf32lriscv"] if arch == "rv32imc" else []
    objects = [arg for arg in args if arg.endswith(".o")]
    rest = [arg for arg in args if not arg.endswith(".o")]
    libraries = []
    if merge_libraries:
        while "-l" in rest:
            pos = rest.index("-l")
            libraries.append(rest[pos + 1])
            del rest[pos:pos + 2]
    group = ["--start-group", *libraries, "--end-group"] if libraries else []
    subprocess.run([ld, "-r", "--no-relax", "--gc-sections", "-u", "mpy_init",
                    "-T", MERGE_SCRIPT, *flags, "-o", merged, *objects, *group], check=True)
    subprocess.run([strip, "--strip-unneeded", merged], check=True)
    check_relocations(merged)
    return subprocess.run([sys.executable, mpy_ld, *rest, merged]).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (subprocess.CalledProcessError, ValueError) as error:
        sys.exit(f"merge_link: {error}")
