/* Arduino GIGA R1 WiFi with the GIGA Display Shield. Read the radio firmware
   and graphics constants in place from the last megabyte of QSPI. Process this
   script before stm32h747.ld so its .text wildcard leaves these constants here. */

MEMORY
{
    FLASH_CYW43 (r) : ORIGIN = 0x90F00000, LENGTH = 1024K
}

SECTIONS
{
    .cyw43_fw :
    {
        . = ALIGN(4);
        KEEP(*(.cyw43_fw*))
        . = ALIGN(4);
    } > FLASH_CYW43

    .qspi_rodata :
    {
        . = ALIGN(4);
        KEEP(*(.qspi_rodata*))

        /* LVGL's generated Python lookup tables, types and repr strings.
           Leave callable objects in internal flash. Their buffer protocol
           can hand out a pointer to a field, including to a file write
           that takes QSPI out of memory-mapped mode. */
        *(.rodata.lvgl_globals_table .rodata.lvgl_globals_table.*)
        *(.rodata.obj_locals_dict_table .rodata.obj_locals_dict_table.*)
        *(.rodata.mp_lv_*_type .rodata.mp_lv_*_type.*)
        *(.rodata.mp_lv_*_type_base .rodata.mp_lv_*_type_base.*)
        *(.rodata.mp_lv_*_locals_dict .rodata.mp_lv_*_locals_dict.*)
        *(.rodata.mp_lv_*_locals_dict_table .rodata.mp_lv_*_locals_dict_table.*)
        *(.rodata.LV_*_locals_dict .rodata.LV_*_locals_dict.*)
        *(.rodata.LV_*_locals_dict_table .rodata.LV_*_locals_dict_table.*)
        *(.rodata.ENUM_LV_*_locals_dict .rodata.ENUM_LV_*_locals_dict.*)
        *(.rodata.ENUM_LV_*_locals_dict_table .rodata.ENUM_LV_*_locals_dict_table.*)
        *(.rodata.mp_lv_*_print*.str1.*)

        /* LVGL's glyph and kerning tables sit beside its bitmaps. */
        *(.rodata.glyph_dsc .rodata.glyph_dsc.*)
        *(.rodata.kern_class_values .rodata.kern_class_values.*)
        *(.rodata.kern_left_class_mapping .rodata.kern_left_class_mapping.*)
        *(.rodata.kern_right_class_mapping .rodata.kern_right_class_mapping.*)
        *(.rodata.unicode_list_[0-9]*)

        /* The alternate pygraphics font bitmaps. */
        *(.rodata.font_8x14 .rodata.font_8x14.*)
        *(.rodata.font_8x16 .rodata.font_8x16.*)
        . = ALIGN(4);
    } > FLASH_CYW43
}
