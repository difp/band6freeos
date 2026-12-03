/*
 * Minimal position-independent payload used by make_blob.py.
 *
 * It proves that bytes written to the inactive slot can be executed from the
 * QSPI window: it writes two markers to SRAM and then spins.
 *
 * It must be position independent: the blob is loaded at slot_base + 10, so
 * PC-relative literal loads would point at the wrong place.  movw/movt build
 * the SRAM addresses directly.
 *
 * Build:
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb -o shellcode.o shellcode.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text shellcode.o shellcode.bin
 */
    .syntax unified
    .thumb
    .section .text
    .global _start
_start:
    movw    r0, #0x0100
    movt    r0, #0x2000
    movw    r1, #0xbeef
    movt    r1, #0xdead
    str     r1, [r0]
    movw    r0, #0x0104
    movt    r0, #0x2000
    movs    r1, #0x42
    str     r1, [r0]
1:
    b       1b
