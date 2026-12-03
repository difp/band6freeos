/*
 * Reset/vector entry for the minimal C OS image.
 *
 * The trampoline passes the stage-1 handoff in r0.  Only .bss is cleared;
 * this image has no .data copy and no libc.  The OS is linked at
 * 0x16022400, so the vector table is at the start of the Qq payload.
 *
 * Every exception vector points at os_fault, which requests a system reset
 * instead of branching through a zero vector.  That matters for the RAM
 * rehearsal: an unexpected fault must return the band to the stock image,
 * not leave it executing whatever sits at address 0.
 *
 * SPDX-License-Identifier: MIT
 */
    .syntax unified
    .thumb

    .section .vectors, "a", %progbits
    .global os_vectors
os_vectors:
    .word   0x2007E000              @ initial SP
    .word   os_reset + 1            @ reset, Thumb
    .rept   62                      @ NMI, HardFault and every IRQ
    .word   os_fault + 1
    .endr

    .section .text, "ax", %progbits
    .global os_reset
    .type os_reset, %function
    .thumb_func
os_reset:
    mov     r3, r0                  @ keep the handoff pointer
    ldr     r0, =__bss_start
    ldr     r1, =__bss_end
    movs    r2, #0
1:  cmp     r0, r1
    bhs     2f
    str     r2, [r0], #4
    b       1b
2:  mov     r0, r3                  @ restore the handoff pointer
    bl      os_main
3:  b       3b
    .size os_reset, . - os_reset

    .global os_fault
    .type os_fault, %function
    .thumb_func
os_fault:
    ldr     r0, =0xE000ED0C         @ AIRCR
    ldr     r1, =0x05FA0004         @ VECTKEY | SYSRESETREQ
    str     r1, [r0]
4:  b       4b
    .ltorg
    .size os_fault, . - os_fault
