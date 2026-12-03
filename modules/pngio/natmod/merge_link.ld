/* Merge for merge_link.py: keep Xtensa literal pools apart from code. */
SECTIONS
{
  .literal 0 : { *(.literal .literal.*) }
  .text 0 : { *(.text .text.*) }
}
