/*
 * demo_firmware.c - exported data layout used by the mock backend.
 *
 * This is NOT a bootable firmware image. It is a tiny, linked ARM ELF whose
 * symbol table gives the mock backend real symbol names, addresses, sizes and
 * RAM/flash placement. The mock synthesizes values for the globals below and
 * serves the read-only g_lut table from the ELF image itself.
 *
 * Rebuild from this directory with:
 *   arm-none-eabi-gcc -mcpu=cortex-m3 -mthumb -Os -ffreestanding -fno-common \
 *     -nostdlib -nostartfiles -g0 -Wl,--build-id=none \
 *     -Wl,-T,demo_firmware.ld -o demo_firmware.elf demo_firmware.c
 */
#include <stdint.h>

volatile int32_t g_pos;       /* triangle sweep, 0..500, period 40 ticks */
volatile int32_t g_err;       /* g_pos - 250 */
volatile int32_t g_base = 120; /* constant */
volatile int32_t g_kp = 3;     /* constant */
volatile uint32_t g_lost;      /* tick / 4 */
volatile uint8_t g_flags;      /* tick & 0x07 */
volatile int16_t g_pwm;        /* g_err * g_kp / 4, truncated */
volatile float g_temp;         /* 25.0 + 2.0 * sin(tick * 0.25) */
volatile uint8_t g_history[16]; /* g_history[i] = (tick + 7*i) & 0xFF */

/* Not simulated: the mock falls back to the ELF bytes for this const table. */
const uint32_t g_lut[4] = {
    0x11223344u, 0x55667788u, 0x99AABBCCu, 0xDDEEFF00u,
};

/* Keeps a real .text section (and a FUNC symbol) in the fixture. list_symbols
 * only exposes data objects, so this function is not offered as a variable. */
int demo_fw_entry(void)
{
    g_pos = g_base;
    return (int)g_pos;
}
