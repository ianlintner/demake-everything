/* Game Boy conformance skeleton (SPEC-V2 section 5). Original code, no assets.
 *
 * Variables the QA plan reads by name:
 *   booted       1 once running
 *   presses      A button presses
 *   sound_writes sound-register writes (one per A press)
 *   saved_value  value read back from battery SRAM at boot (START saves 42)
 */
#include <gb/gb.h>
#include <gbdk/console.h>
#include <stdint.h>
#include <stdio.h>

volatile uint8_t booted;
volatile uint8_t presses;
volatile uint8_t sound_writes;
volatile uint8_t saved_value;

#define SRAM_VALUE ((volatile uint8_t *)0xA000)
#define SRAM_MAGIC ((volatile uint8_t *)0xA001)
#define MAGIC 0x5A

static void beep(void) {
    NR52_REG = 0x80;
    NR51_REG = 0xFF;
    NR50_REG = 0x77;
    NR11_REG = 0x80;
    NR12_REG = 0xF3;
    NR13_REG = 0x00;
    NR14_REG = 0xC7;
    sound_writes++;
}

void main(void) {
    uint8_t now, prev = 0;

    ENABLE_RAM;
    if (*SRAM_MAGIC == MAGIC) {
        saved_value = *SRAM_VALUE;
    }
    DISABLE_RAM;

    cls();
    printf("CONFORMANCE\n");
    printf("GAME BOY DMG\n");
    DISPLAY_ON;
    SHOW_BKG;
    booted = 1;

    while (1) {
        vsync();
        now = joypad();
        if ((now & J_A) && !(prev & J_A)) {
            presses++;
            beep();
        }
        if ((now & J_START) && !(prev & J_START)) {
            ENABLE_RAM;
            *SRAM_VALUE = 42;
            *SRAM_MAGIC = MAGIC;
            DISABLE_RAM;
        }
        prev = now;
    }
}
