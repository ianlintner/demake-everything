/* Game Boy Color conformance skeleton (SPEC-V2 section 5). Original code, no assets.
 *
 * Variables the QA plan reads by name:
 *   booted       1 once running
 *   presses      A button presses
 *   sound_writes sound-register writes (one per A press)
 *   saved_value  value read back from battery SRAM at boot (START saves 42)
 *   cgb_mode     1 when the CPU reports Game Boy Color hardware
 *
 * The screen shows seven bars of four palette entries each, so a capture
 * carries far more than the four shades of a DMG.
 */
#include <gb/gb.h>
#include <gb/cgb.h>
#include <gbdk/console.h>
#include <stdint.h>
#include <stdio.h>

volatile uint8_t booted;
volatile uint8_t presses;
volatile uint8_t sound_writes;
volatile uint8_t saved_value;
volatile uint8_t cgb_mode;

#define SRAM_VALUE ((volatile uint8_t *)0xA000)
#define SRAM_MAGIC ((volatile uint8_t *)0xA001)
#define MAGIC 0x5A

#define SOLID_TILE 250 /* four solid tiles, colour index 0..3 */
#define BAR_COLS 2
#define BAR_ROWS 4
#define BAR_TOP 8

static const uint8_t solid[4 * 16] = {
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00,
    0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00, 0xFF,
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
};

static palette_color_t pal[4];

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

/* Palette 0 carries the text; palettes 1..7 are the colour bars. */
static void load_palettes(void) {
    uint8_t p, c;

    pal[0] = RGB(31, 31, 31);
    pal[1] = RGB(20, 20, 20);
    pal[2] = RGB(10, 10, 10);
    pal[3] = RGB(0, 0, 0);
    set_bkg_palette(0, 1, pal);
    for (p = 1; p < 8; p++) {
        for (c = 0; c < 4; c++) {
            pal[c] = RGB((p * 5 + c * 3) & 31, (p * 9 + c * 7) & 31, (31 - p * 3 - c * 6) & 31);
        }
        set_bkg_palette(p, 1, pal);
    }
}

static void draw_bars(void) {
    uint8_t x, y, p;
    uint8_t tile, attr;

    set_bkg_data(SOLID_TILE, 4, solid);
    for (p = 1; p < 8; p++) {
        for (y = 0; y < BAR_ROWS; y++) {
            tile = SOLID_TILE + y;
            attr = p;
            for (x = 0; x < BAR_COLS; x++) {
                set_bkg_tiles((p - 1) * BAR_COLS + x, BAR_TOP + y, 1, 1, &tile);
                VBK_REG = VBK_ATTRIBUTES;
                set_bkg_tiles((p - 1) * BAR_COLS + x, BAR_TOP + y, 1, 1, &attr);
                VBK_REG = VBK_TILES;
            }
        }
    }
}

void main(void) {
    uint8_t now, prev = 0;

    ENABLE_RAM;
    if (*SRAM_MAGIC == MAGIC) {
        saved_value = *SRAM_VALUE;
    }
    DISABLE_RAM;

    cgb_mode = (_cpu == CGB_TYPE);
    if (cgb_mode) {
        load_palettes();
    }

    cls();
    printf("CONFORMANCE\n");
    printf("GAME BOY COLOR\n");
    if (cgb_mode) {
        draw_bars();
    }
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
