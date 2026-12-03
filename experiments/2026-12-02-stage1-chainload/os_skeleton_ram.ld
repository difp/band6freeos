/* Minimal C OS linked in SRAM for the BLE RAM rehearsal.
 *
 * The image is uploaded into 0x20063800..0x20067000 by upload_shell.S over the
 * proven 2021-channel code-exec primitive.  That 14 KiB hole is the only
 * range a live SRAM dump showed empty and stable while the stock app ran; the
 * stock firmware keeps a flag byte at 0x2006708c, so the image must stay
 * below it.  It is never written to flash, and the vectors point inside the
 * uploaded copy so a RAM start needs no relocation.
 */
ENTRY(os_reset)

MEMORY
{
    OS  (rwx) : ORIGIN = 0x20063800, LENGTH = 0x00003800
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
