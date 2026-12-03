/* Minimal C OS linked in the QSPI alias window. */
ENTRY(os_reset)

MEMORY
{
    OS  (rx) : ORIGIN = 0x16022400, LENGTH = 0x2DC000
    RAM (rw) : ORIGIN = 0x20010000, LENGTH = 0x00020000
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
