/* Minimal C OS linked in SRAM for the BLE RAM rehearsal.
 *
 * The image is uploaded into 0x20060000..0x20070000 by write_shell.S over the
 * proven 2021-channel code-exec primitive.  It is never written to flash, and
 * the vectors point inside the uploaded copy so a RAM start needs no
 * relocation.
 */
ENTRY(os_reset)

MEMORY
{
    OS  (rwx) : ORIGIN = 0x20060000, LENGTH = 0x00010000
    RAM (rw)  : ORIGIN = 0x20010000, LENGTH = 0x00020000
}

SECTIONS
{
    .vectors : {
        KEEP(*(.vectors))
    } > OS

    .text : {
        *(.text*)
        *(.rodata*)
        *(.data*)
    } > OS

    .bss (NOLOAD) : {
        __bss_start = .;
        *(.bss*)
        *(COMMON)
        __bss_end = .;
    } > RAM

    /DISCARD/ : {
        *(.ARM.exidx*)
        *(.ARM.attributes)
        *(.comment)
    }
}
