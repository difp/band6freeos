/*
 * Minimal RAM test image for --mode ram.
 *
 * It does not touch a peripheral: the reset handler stores a magic word and
 * the stack pointer to a fixed SRAM cell, waits a bounded number of cycles,
 * then requests a reset.  That is enough for the offline PoC to prove that
 * the overflow handed control to an image at a fixed address with a fresh
 * stack and VTOR, and that no flash was written.  IMG_DELAY can be lowered
 * for an offline reset-path test; the live artifact uses the default.
 *
 * Build (stage82.py does this):
 *   arm-zephyr-eabi-as --defsym IMG_ADDR=... --defsym IMG_STACK=... \
 *       --defsym IMG_LEN=... -o ram_image.o ram_image.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text ram_image.o ram_image.bin
 *
 * The CRC word at +0x10 is patched by the builder.
 *
 * Layout:
 *   +0x00  header: SP, reset, "MIB6", length, CRC16
 *   +0x40  fault handler (SYSRESETREQ, no stack use)
 *   +0x80  32-entry vector table: SP, reset, then every fault/IRQ vector
 *          points at the fault handler.  VTOR is set to this table, so an
 *          unexpected fault resets the band instead of jumping through the
 *          header words at +0x08/+0x0c.
 *   +0x100 reset handler
 */
    .syntax unified
    .thumb
    .section .text

    .ifndef IMG_DELAY
    .set    IMG_DELAY, 0x04000000
    .endif

    .word   IMG_STACK           @ +0x00 initial SP
    .word   IMG_ADDR + 0x101    @ +0x04 reset vector
    .word   0x3642494d          @ +0x08 "MIB6"
    .word   IMG_LEN             @ +0x0c length
    .word   0                   @ +0x10 CRC16, patched by stage82.py
    .space  0x20 - 0x14         @ +0x14 .. +0x1f

    @ Any fault after VTOR is installed lands here.  It must not use the
    @ stack (a fault may have been a stack fault) and must not loop: the
    @ reset is the only safe exit.
    .org    0x40
fault_handler:
    movw    r0, #0xed0c
    movt    r0, #0xe000
    movw    r1, #0x0004
    movt    r1, #0x05fa
    str     r1, [r0]            @ SYSRESETREQ
1:  b       1b

    @ 32 vectors: initial SP, reset, then NMI/HardFault/.../IRQ15 all go to
    @ the fault handler.  PRIMASK is set by the shellcode, so only faults can
    @ arrive here, but a stray IRQ also resets instead of running code.
    .org    0x80
    .word   IMG_STACK
    .word   IMG_ADDR + 0x101
    .rept   30
    .word   IMG_ADDR + 0x41
    .endr

    .org    0x100
_start:
    movw    r0, #0xc0de
    movt    r0, #0x600d
    movw    r1, #0xcf00
    movt    r1, #0x2007
    mov     r2, sp
    str     r2, [r1, #4]        @ observed stack
    str     r0, [r1]            @ marker (the PoC stops on this write)

    @ A live test must not spin forever with interrupts disabled.  Wait a
    @ bounded number of cycles, then request a reset so the band returns to
    @ the stock image even if the watchdog is not running.
    movw    r3, #(IMG_DELAY & 0xffff)
    movt    r3, #((IMG_DELAY >> 16) & 0xffff)
1:
    subs    r3, r3, #1
    bne     1b
    movw    r0, #0xed0c
    movt    r0, #0xe000
    movw    r1, #0x0004
    movt    r1, #0x05fa
    str     r1, [r0]            @ SYSRESETREQ
2:
    b       2b
