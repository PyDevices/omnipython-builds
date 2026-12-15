/* Merge every object of one native module into one section of each kind, with
   a symbol for each section that can receive import-time fixups. Keep Xtensa's
   literal pools apart from its code. */
SECTIONS
{
  .literal 0 : { *(.literal .literal.*) }
  .text 0 : { *(.text .text.*) }
  .rodata 0 : { natmod_rodata = .; *(.rodata .rodata.* .srodata .srodata.*) }
  .data.rel.ro 0 : { natmod_relro = .; *(.data.rel.ro .data.rel.ro.*) }
  .bss 0 : { *(.bss .bss.* .sbss .sbss.* COMMON) }
}
