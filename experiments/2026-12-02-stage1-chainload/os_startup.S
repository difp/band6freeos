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
#ifdef OS_RAM_BOOT
    /* Retained-RAM breadcrumb: only 0x2007F000..0x20080000 survives the
     * SYSRESETREQ that ends a failed rehearsal (measured 2026-12-03). */
    ldr     r0, =0x2007F000
    ldr     r1, =0x3052534F         @ "OSR0"
    str     r1, [r0]
#endif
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
#ifdef OS_RAM_BOOT
    /* Leave the fault frame in the retained page, which survives the reset. */
    mrs     r0, msp
    ldr     r2, =0x2007F100
    ldr     r3, =0x21544C46         @ "FLT!"
    str     r3, [r2]
    str     r0, [r2, #0x20]         @ MSP at the fault
    ldr     r3, [r0, #24]           @ stacked PC
    str     r3, [r2, #4]
    ldr     r3, [r0, #20]           @ stacked LR
    str     r3, [r2, #8]
    ldr     r3, [r0, #28]           @ stacked xPSR
    str     r3, [r2, #12]
    mrs     r3, ipsr
    str     r3, [r2, #16]
    ldr     r3, =0xE000ED28         @ CFSR
    ldr     r3, [r3]
    str     r3, [r2, #20]
    ldr     r3, =0xE000ED2C         @ HFSR
    ldr     r3, [r3]
    str     r3, [r2, #24]
    ldr     r3, =0xE000ED34         @ MMFAR
    ldr     r3, [r3]
    str     r3, [r2, #28]
    ldr     r3, =0xE000ED38         @ BFAR
    ldr     r3, [r3]
    str     r3, [r2, #32]
#endif
    ldr     r0, =0xE000ED0C         @ AIRCR
    ldr     r1, =0x05FA0004         @ VECTKEY | SYSRESETREQ
    str     r1, [r0]
4:  b       4b
    .ltorg
    .size os_fault, . - os_fault
