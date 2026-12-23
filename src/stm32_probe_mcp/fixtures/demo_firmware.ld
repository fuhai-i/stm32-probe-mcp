/* Minimal linker script for the demo fixture (STM32F103RC-like memory map). */
ENTRY(demo_fw_entry)

MEMORY
{
    FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 64K
    RAM   (rwx) : ORIGIN = 0x20000000, LENGTH = 20K
}

SECTIONS
{
    .text :
    {
        KEEP(*(.text.demo_fw_entry))
        *(.text*)
    } > FLASH

    .rodata :
    {
        *(.rodata*)
    } > FLASH

    /* Initial values live in flash (LMA) and are copied to RAM by startup code
     * in a real firmware. The mock image maps the segment at its RAM VMA. */
    .data :
    {
        *(.data*)
        *(.ARM.exidx*)
    } > RAM AT > FLASH

    .bss (NOLOAD) :
    {
        *(.bss*)
        *(COMMON)
    } > RAM

    /DISCARD/ :
    {
        *(.comment)
        *(.note*)
        *(.ARM.attributes)
    }
}
