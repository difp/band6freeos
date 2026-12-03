/*
 * Stage-1 chainload trampoline.
 *
 *   r0 = pointer to struct stage1_handoff (passed through to the OS)
 *   r1 = OS vector table address (QSPI alias)
 *   r2 = OS initial MSP
 *   r3 = OS reset handler (Thumb address)
 *
 * Disables the MPU and SysTick, masks interrupts, points VTOR at the OS
 * vector table, switches to the OS stack and branches.  The OS is expected
 * to configure clocks, MPU and interrupts for itself.
 *
 * SPDX-License-Identifier: MIT
 */
    .syntax unified
    .thumb
    .section .text, "ax", %progbits
    .global stage1_jump
    .type stage1_jump, %function
    .thumb_func
stage1_jump:
    cpsid   i
    ldr     r4, =0xE000ED94         @ MPU_CTRL
    movs    r5, #0
    str     r5, [r4]
    dsb
    isb
    ldr     r4, =0xE000E010         @ SYST_CSR
    str     r5, [r4]
    ldr     r4, =0xE000ED08         @ SCB_VTOR
    str     r1, [r4]
    dsb
    isb
    msr     msp, r2
    dsb
    isb
    bx      r3
    .ltorg
    .size stage1_jump, . - stage1_jump
