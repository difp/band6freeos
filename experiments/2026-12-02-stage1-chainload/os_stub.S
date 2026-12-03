/*
 * Synthetic OS stub for the Unicorn trampoline test.  It records the
 * handoff pointer (r0) and a marker, then loops.  It is not part of any
 * firmware image.
 *
 * SPDX-License-Identifier: MIT
 */
    .syntax unified
    .thumb
    .section .text
    .global os_start
    .type os_start, %function
    .thumb_func
os_start:
    ldr     r2, =0x2007F004
    str     r0, [r2]                @ handoff pointer passed by stage-1
    ldr     r0, =0x2007F000
    ldr     r1, =0x600DC0DE
    str     r1, [r0]                @ marker
1:  b       1b
    .ltorg
    .size os_start, . - os_start
