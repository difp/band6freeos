# Load the SRAM image through GDB. No flash write.
#
# Terminal 1:
#   JLinkGDBServer -device DA14697 -if SWD -speed 4000
#
# Terminal 2:
#   arm-zephyr-eabi-gdb build/miband6-ram/zephyr/zephyr.elf
#   (gdb) source scripts/jlink/ramboot.gdb
#
# If "monitor reset halt" is rejected, delete that line and retry with only
# "monitor halt". Record which variant worked in the experiment log.

set pagination off
set confirm off
set remotetimeout 30

target remote :2331
monitor halt
monitor reset halt

# Writes only to SRAM (the image is linked at 0x20000000 when CONFIG_XIP=n).
load

# Stop at main so the banner has a chance to appear after continuing.
tbreak main
continue

info registers pc sp
info symbol $pc
bt
