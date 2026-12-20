/* NES conformance skeleton (SPEC-V2 section 5). Original code, no assets.
 *
 * Variables the QA plan reads by name:
 *   booted       1 once running
 *   presses      A button presses
 *   sound_writes APU register writes (one beep per A press)
 *   apu_status   $4015 read straight after the beep (bit 0 = pulse 1 length counter running)
 *   scroll_x     horizontal scroll of the playfield, advanced every frame
 *   sprite0_hits frames in which the sprite-0 hit flag rose (the HUD split fired)
 *
 * The GBDK mos6502:nes cartridge has no battery RAM, so there is no save probe.
 * The screen shows a still HUD strip, 13 palette colours in four bars that scroll
 * sideways under it (sprite-0 split keeps the strip in place), and one sprite.
 */
#include <nes/nes.h>
#include <gbdk/console.h>
#include <stdint.h>
#include <stdio.h>

volatile uint8_t booted;
volatile uint8_t presses;
volatile uint8_t sound_writes;
volatile uint8_t apu_status;
volatile uint8_t scroll_x;
volatile uint8_t sprite0_hits;

#define REG(addr) (*(volatile uint8_t *)(addr))
#define APU_PULSE1_CTRL 0x4000
#define APU_PULSE1_LOW 0x4002
#define APU_PULSE1_HIGH 0x4003
#define APU_STATUS 0x4015
#define PPU_SCROLL 0x2005

#define SOLID_TILE 200u /* four solid tiles: colour index 0..3 */
#define STRIP_ROW 2    /* rows 2 and 3 are the HUD strip */
#define BAR_TOP 6
#define SPLIT_TIMEOUT 6000

static const uint8_t solid[4 * 16] = {
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
};

static const palette_color_t bkg_pal[4][4] = {
    {RGB_BLACK, RGB_DARKGRAY, RGB_LIGHTGRAY, RGB_WHITE},
    {RGB_BLACK, RGB_RED, RGB_DARKRED, RGB_PINK},
    {RGB_BLACK, RGB_GREEN, RGB_DARKGREEN, RGB_CYAN},
    {RGB_BLACK, RGB_BLUE, RGB_YELLOW, RGB_PURPLE},
};

static void beep(void) {
    REG(APU_STATUS) = 0x01;      /* enable pulse 1 */
    REG(APU_PULSE1_CTRL) = 0xBF; /* 50% duty, length halt, constant volume 15 */
    REG(APU_PULSE1_LOW) = 0x80;
    REG(APU_PULSE1_HIGH) = 0x08; /* length counter load */
    apu_status = REG(APU_STATUS);
    sound_writes++;
}

/* One palette per frame, entry by entry: measured on emu-qa, set_bkg_palette()
 * left the default palette on screen and queueing sixteen entries in one frame
 * overflowed the transfer buffer (it is flushed by vsync()). */
static void load_palettes(void) {
    uint8_t p, c;

    for (p = 0; p < 4; p++) {
        for (c = 0; c < 4; c++) {
            set_bkg_palette_entry(p, c, bkg_pal[p][c]);
        }
        vsync();
    }
    set_sprite_palette_entry(0, 1, RGB_YELLOW);
    vsync();
}

static void draw_screen(void) {
    uint8_t x, y, p, k;
    uint8_t row[16];

    set_bkg_data(SOLID_TILE, 4, solid);

    cls();
    gotoxy(0, 0);
    printf("CONFORMANCE");
    gotoxy(0, 1);
    printf("NINTENDO ENTERTAINMENT SYSTEM");

    /* HUD strip: opaque tiles so sprite 0 has a background pixel to hit. */
    for (x = 0; x < 16; x++) row[x] = (uint8_t)(SOLID_TILE + 2);
    for (y = STRIP_ROW; y < STRIP_ROW + 2; y++) {
        set_bkg_tiles(0, y, 16, 1, row);
        set_bkg_tiles(16, y, 16, 1, row);
    }

    /* Four palette bars, each four colour indices tall, 16 px wide. */
    for (p = 0; p < 4; p++) {
        for (k = 0; k < 4; k++) {
            for (x = 0; x < 4; x++) row[x] = (uint8_t)(SOLID_TILE + k);
            for (y = 0; y < 2; y++) {
                set_bkg_tiles(p * 4, BAR_TOP + k * 2 + y, 4, 1, row);
            }
        }
    }
    /* One attribute byte per 16x16 block (palette number); bar p covers blocks 2p..2p+1. */
    for (x = 0; x < 16; x++) row[x] = (x >> 1) & 3;
    for (k = 0; k < 4; k++) {
        set_bkg_attributes_nes16x16(0, BAR_TOP / 2 + k, 16, 1, row);
    }
}

void main(void) {
    uint8_t now, prev = 0;
    uint16_t t;

    draw_screen();
    set_sprite_data(0, 1, solid + 16);
    set_sprite_tile(0, 0); /* sprite 0: lies over the HUD strip */
    move_sprite(0, 8, 24);
    set_sprite_tile(1, 0); /* a free-moving sprite */
    move_sprite(1, 100, 100);
    SHOW_BKG;
    SHOW_SPRITES;
    DISPLAY_ON;
    booted = 1;
    vsync();
    load_palettes();

    while (1) {
        vsync();
        now = joypad();
        if ((now & J_A) && !(prev & J_A)) {
            presses++;
            beep();
        }
        prev = now;
        scroll_x++;

        /* Sprite-0 split: the HUD strip is drawn unscrolled; once the hit flag
         * rises, the playfield below it gets this frame's horizontal scroll. */
        t = 0;
        while ((PPUSTATUS & 0x40) && ++t < SPLIT_TIMEOUT) {}
        t = 0;
        while (!(PPUSTATUS & 0x40) && ++t < SPLIT_TIMEOUT) {}
        if (PPUSTATUS & 0x40) {
            sprite0_hits++;
        }
        REG(PPU_SCROLL) = scroll_x;
        REG(PPU_SCROLL) = 0;
        move_bkg(0, 0);
    }
}
