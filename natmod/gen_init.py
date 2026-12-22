# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Generate a native module's import code from its firmware binding tables.

Pass the bindings included by the native wrapper. You can also pass headers
with table fragments and sources with the string objects those tables use.
The generated C keeps conditional table entries under the original #if
directives so the compiler selects them using the module's configuration.
"""

import argparse
import re
from pathlib import Path

COMMENT = re.compile(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|//[^\n]*|/\*.*?\*/""", re.S)
TABLE = re.compile(r"static\s+const\s+mp_rom_map_elem_t\s+(\w+)\s*\[\s*\]\s*=\s*\{(.*?)^\s*\};", re.S | re.M)
ENTRY = re.compile(r"\{\s*MP_ROM_QSTR\(MP_QSTR_(\w+)\)\s*,\s*MP_ROM_(?:(PTR|INT|QSTR)\((.*?)\)|(TRUE|FALSE))\s*\}\s*,?", re.S)
DIRECTIVE = re.compile(r"#[ \t]*(?:if|ifdef|ifndef|elif|else|endif)\b[^\n]*")
FRAGMENT = re.compile(r"^\s*#[ \t]*define[ \t]+(\w+)[ \t]+(\{[^\n]*)", re.M)
TYPE = re.compile(r"MP_DEFINE_CONST_OBJ_TYPE\(\s*(\w+)\s*,\s*(MP_QSTR_\w+)\s*,\s*([^;]*?)\)\s*;", re.S | re.M)
DICT = re.compile(r"MP_DEFINE_CONST_DICT\(\s*(\w+)\s*,\s*(\w+)\s*\)")
STRING = re.compile(r"MP_DEFINE_STR_OBJ\(\s*(\w+)\s*,\s*(.*?)\)\s*;", re.S)
STATICMETHOD = re.compile(r"MP_DEFINE_CONST_STATICMETHOD_OBJ\(\s*(\w+)\s*,\s*MP_ROM_PTR\(\s*&\s*(\w+)\s*\)\s*\)")


def table_lines(body: str, fragments: dict[str, str], strings: dict[str, str]) -> list[str | tuple[str, str]]:
    lines = []
    while body.strip():
        body = body.lstrip()
        if directive := DIRECTIVE.match(body):
            lines.append(directive[0])
            body = body[directive.end():]
        elif entry := ENTRY.match(body):
            name, kind, value, boolean = entry.groups()
            value = value.strip() if value is not None else None
            if boolean:
                value = f"mp_const_{boolean.lower()}"
            elif kind == "PTR":
                string = strings.get(value[1:].strip()) if value.startswith("&") else None
                value = f"mp_obj_new_str({string}, sizeof({string}) - 1)" if string else f"MP_OBJ_FROM_PTR({value})"
            elif kind == "INT":
                value = f"MP_OBJ_NEW_SMALL_INT({value})"
            else:
                value = f"MP_OBJ_NEW_QSTR({value})"
            lines.append((name, value))
            body = body[entry.end():]
        else:
            token = re.match(r"(\w+)\s*,?", body)
            if token is None or token[1] not in fragments:
                raise ValueError(f"can't read table entry {body.splitlines()[0]!r}")
            lines.extend(table_lines(fragments[token[1]], {}, strings))
            body = body[token.end():]
    return lines


def emit_table(
    output: list[str], lines: list[str | tuple[str, str]], template: str, *, skip_name: bool = False,
) -> None:
    for line in lines:
        if isinstance(line, str):
            output.append(line)
        else:
            name, value = line
            if not (skip_name and name == "__name__"):
                output.append(template.format(name=name, value=value))


def generate(text: str, globals_table: str, type_prefix: str) -> str:
    """Write declarations and import code for the selected module table."""
    text = COMMENT.sub(lambda m: m[1] or "\n" * m[0].count("\n") or " ", text)
    text = text.replace("\\\n", " ")
    strings = dict(STRING.findall(text))
    fragments = dict(FRAGMENT.findall(text))
    tables = {}
    for name, body in TABLE.findall(text):
        try:
            tables[name] = table_lines(body, fragments, strings)
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from error
    if globals_table not in tables:
        raise ValueError(f"no globals table named {globals_table}")

    def storage_name(type_name: str) -> str:
        return type_prefix + type_name.removeprefix("mp_type_") if type_prefix else type_name

    dicts = {name: table for name, table in DICT.findall(text) if table != globals_table}
    types = TYPE.findall(text)
    staticmethods = STATICMETHOD.findall(text)
    output = ["// Generated from the firmware binding tables.", ""]
    for type_name, _, _ in types:
        output.append(f"mp_obj_full_type_t {storage_name(type_name)};")
    for name, table in dicts.items():
        count = f"{table}_count"
        output.append(f"enum {{ {count} = 0")
        emit_table(output, tables[table], "    + 1")
        output.extend([
            "};",
            f"mp_map_elem_t {table}[{count} ? {count} : 1];",
            f"static MP_DEFINE_CONST_DICT_WITH_SIZE({name}, {table}, {count});",
        ])
    for obj, _ in staticmethods:
        output.append(f"mp_rom_obj_static_class_method_t {obj};")

    output.extend([
        "",
        "mp_obj_t mpy_init(mp_obj_fun_bc_t *self, size_t n_args, size_t n_kw, mp_obj_t *args) {",
        "    MP_DYNRUNTIME_INIT_ENTRY",
        "",
    ])
    for obj, fun in staticmethods:
        output.append(f"    {obj}.base.type = &mp_type_staticmethod;")
        output.append(f"    {obj}.fun = MP_OBJ_FROM_PTR(&{fun});")

    for table in dict.fromkeys(dicts.values()):
        output.extend(["    {", "        size_t i = 0;", "        (void)i;"])
        emit_table(output, tables[table], f"        {table}[i++] = (mp_map_elem_t) "
                   "{{ MP_OBJ_NEW_QSTR(MP_QSTR_{name}), {value} }};")
        output.append("    }")

    for type_name, qstr, body in types:
        var = storage_name(type_name)
        flags, *slots = [part.strip() for part in body.split(",")]
        if len(slots) % 2:
            raise ValueError(f"{type_name}: expected pairs of slot names and values")
        output.extend([
            f"    {var}.base.type = &mp_type_type;",
            f"    {var}.flags = {flags};",
            f"    {var}.name = {qstr};",
        ])
        for index, (slot, value) in enumerate(zip(slots[::2], slots[1::2])):
            if slot == "locals_dict":
                value = f"(void *){value}"
            output.append(f"    MP_OBJ_TYPE_SET_SLOT(&{var}, {slot}, {value}, {index});")
        output.append("")

    emit_table(output, tables[globals_table], "    mp_store_global(MP_QSTR_{name}, {value});", skip_name=True)
    output.extend(["", "    MP_DYNRUNTIME_INIT_EXIT", "}", ""])
    return "\n".join(output)


def main() -> None:
    """Read binding sources and write their generated native init."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--table", required=True, help="Firmware globals table to publish")
    parser.add_argument("--type-prefix", default="", help="Prefix for generated type storage names")
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("sources", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        text = "\n".join(path.read_text() for path in args.sources)
        args.output.write_text(generate(text, args.table, args.type_prefix))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"gen_init: {error}\n")


if __name__ == "__main__":
    main()
