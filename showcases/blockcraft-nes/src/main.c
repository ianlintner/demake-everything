/*
 * BLOCKCRAFT '85: 3D voxel sandbox -> 2D NES demake (GBDK-2020 mos6502:nes).
 * Original code and tile art (tools/gen_tiles.py); no third-party assets.
 *
 * NES adaptation notes
 *  - The world is 48x13 blocks of 16x16 px. Each block is a 2x2 group of 8x8
 *    background tiles, so one attribute-table palette (per 16x16 area) colours one block.
 *  - The single-screen nametable is a ring of 16 block columns; the camera snaps in
 *    whole blocks and streams one new column per step, so the ring never aliases.
 *  - No window layer: the 4-row HUD is a fixed strip. Sprite 0 sits on its last pixel
 *    row; once the sprite-0 hit flag rises, $2005 gets the camera scroll for the world.
 *  - Sound is the APU: pulse 1 for tones, noise for the mining crunch.
 *
 * State the QA script reads by symbol is deliberately non-static.
 */
#include <nes/nes.h>
#include <stdint.h>
#include "tiles.h"

#define REG(addr) (*(volatile uint8_t *)(addr))
#define APU_PULSE1_CTRL 0x4000
#define APU_PULSE1_SWEEP 0x4001
#define APU_PULSE1_LOW 0x4002
#define APU_PULSE1_HIGH 0x4003
#define APU_NOISE_CTRL 0x400C
#define APU_NOISE_PERIOD 0x400E
#define APU_NOISE_LEN 0x400F
#define APU_STATUS 0x4015
#define PPU_SCROLL 0x2005

#define WORLD_W 48U
#define WORLD_H 13U
#define VIEW_W 16U /* blocks across one screen == ring size */
#define HUD_PIX 32U /* HUD strip height in pixels */
#define SPLIT_TIMEOUT 2500U
#define DAY_FRAMES 900U

#define PAL_SKY 0U
#define PAL_GRASS 1U
#define PAL_DIRT 2U
#define PAL_STONE 3U /* also the HUD */

#define OPAL_MINER 0U
#define OPAL_RETICLE 1U
#define OPAL_SLIME 2U
#define OPAL_HEART 3U

#define OAM_SPLIT 0U
#define OAM_HEAD 1U
#define OAM_BODY 2U
#define OAM_RET 3U /* 3..6 */
#define OAM_SLIME 7U /* 7..8 */
#define OAM_HEART 9U /* 9..11 */

enum Mode { MODE_TITLE = 0, MODE_PLAY = 1, MODE_CRAFT = 2 };
enum Slot { SLOT_PICK = 0, SLOT_DIRT, SLOT_WOOD, SLOT_STNE, SLOT_PLNK, SLOT_TRCH };

static uint8_t world[WORLD_H][WORLD_W];
static uint8_t surf_y[WORLD_W];
static uint8_t tbuf[64];
static uint8_t abuf[32];

/* QA-visible state (non-static so the .sym file carries each name) */
uint8_t game_mode = MODE_TITLE;
uint8_t mined_count = 0;
uint8_t placed_count = 0;
uint8_t player_tx = 0; /* world block column of the miner */
uint8_t scroll_tile = 0; /* camera, in blocks */
uint8_t inv_dirt = 2;
uint8_t inv_wood = 1;
uint8_t inv_stne = 0;
uint8_t inv_ore = 0;
uint8_t inv_plnk = 0;
uint8_t inv_trch = 0;
uint8_t pick_lv = 1;
uint8_t hearts = 3;
uint8_t slot = SLOT_PICK;
uint8_t day_phase = 0; /* 0 day, 1 dusk, 2 night */
uint8_t sfx_count = 0; /* APU sounds started */
uint8_t apu_status = 0; /* $4015 read straight after the last tone */
uint8_t sprite0_hits = 0; /* frames in which the HUD split fired */

static uint16_t px = 36;
static int16_t py = 0;
static int8_t vy = 0;
static uint8_t on_ground = 0;
static int8_t facing = 1;
static int8_t aim_dy = 0;
static uint8_t walk_anim = 0;
static uint8_t hurt_cd = 0;
static uint16_t cam_x = 0;
static uint8_t craft_cur = 0;
static const char *craft_msg = "A:CRAFT  ST:PLAY    ";
static uint16_t day_tick = 0;
static uint8_t frame_cnt = 0;
static uint8_t chime_timer = 0;

static uint8_t slime_alive = 1;
static uint16_t sx = 224;
static int8_t slime_dir = -1;

/* ---- palettes ----------------------------------------------------------- */

/* Background palettes per phase (entry 0 is the shared backdrop / sky). */
static const uint8_t BG_PAL[3][16] = {
    {0x21, 0x30, 0x31, 0x01, 0x21, 0x2A, 0x1A, 0x09, 0x21, 0x27, 0x17, 0x07, 0x21, 0x10, 0x00, 0x0F},
    {0x26, 0x37, 0x27, 0x06, 0x26, 0x19, 0x0A, 0x0F, 0x26, 0x27, 0x17, 0x07, 0x26, 0x10, 0x00, 0x0F},
    {0x02, 0x10, 0x00, 0x0F, 0x02, 0x0A, 0x09, 0x0F, 0x02, 0x17, 0x07, 0x0F, 0x02, 0x10, 0x2D, 0x0F},
};
/* Sprite palettes: entries 1..3 of each (entry 0 is transparent). */
static const uint8_t SPR_PAL[12] = {
    0x0F, 0x12, 0x36, /* miner */
    0x28, 0x28, 0x28, /* reticle */
    0x3A, 0x2A, 0x0A, /* slime */
    0x06, 0x16, 0x0F, /* heart */
};
extern uint8_t _crt0_paletteShadow[32];
extern uint8_t attribute_row_dirty, attribute_column_dirty;
static uint8_t pal_idx = 16; /* next background entry to write; 16 = done */
static uint8_t spr_idx = 12; /* next sprite entry to write; 12 = done */

/* The library's palette entry setter mis-addresses entries on this build, so the palette
 * shadow RAM that crt0 uploads every vblank is written directly. */
static void pal_step(void) {
    uint8_t i;
    if (pal_idx < 16U) {
        for (i = 0; i < 16U; i++) _crt0_paletteShadow[i] = BG_PAL[day_phase][i];
        pal_idx = 16;
    }
    if (spr_idx < 12U) {
        for (i = 0; i < 4U; i++) {
            _crt0_paletteShadow[16U + i * 4U] = BG_PAL[day_phase][0];
            _crt0_paletteShadow[17U + i * 4U] = SPR_PAL[i * 3U];
            _crt0_paletteShadow[18U + i * 4U] = SPR_PAL[i * 3U + 1U];
            _crt0_paletteShadow[19U + i * 4U] = SPR_PAL[i * 3U + 2U];
        }
        spr_idx = 12;
    }
}

/* ---- APU ---------------------------------------------------------------- */

static void apu_init(void) {
    REG(APU_STATUS) = 0x0F;
}

static void sfx_tone(uint16_t period, uint8_t ctrl) {
    REG(APU_PULSE1_CTRL) = ctrl;
    REG(APU_PULSE1_SWEEP) = 0x08;
    REG(APU_PULSE1_LOW) = (uint8_t)(period & 0xFFU);
    REG(APU_PULSE1_HIGH) = (uint8_t)(0x10U | ((period >> 8) & 0x07U));
    apu_status = REG(APU_STATUS);
    sfx_count++;
}

static void sfx_crunch(void) {
    REG(APU_NOISE_CTRL) = 0x1F;
    REG(APU_NOISE_PERIOD) = 0x05;
    REG(APU_NOISE_LEN) = 0x10;
    apu_status = REG(APU_STATUS);
    sfx_count++;
}

static void sfx_jump(void) { sfx_tone(253U, 0x9F); }
static void sfx_place(void) { sfx_tone(507U, 0xDF); }
static void sfx_select(void) { sfx_tone(150U, 0x5A); }
static void sfx_hurt(void) { sfx_tone(900U, 0xDF); }
static void sfx_craft(void) {
    sfx_tone(126U, 0x9F);
    chime_timer = 8;
}

/* ---- tiles and attributes ----------------------------------------------- */

static uint8_t block_pal(uint8_t b) {
    switch (b) {
    case B_SKY:
    case B_CLOUD:
    case B_CAVE:
        return PAL_SKY;
    case B_GRASS:
    case B_LEAVES:
        return PAL_GRASS;
    case B_DIRT:
    case B_WOOD:
    case B_PLANKS:
    case B_TORCH:
    case B_ORE:
        return PAL_DIRT;
    default:
        return PAL_STONE;
    }
}

static uint8_t is_solid(uint8_t t) {
    return (t == B_GRASS || t == B_DIRT || t == B_STONE || t == B_ORE || t == B_BEDROCK || t == B_WOOD ||
            t == B_LEAVES || t == B_PLANKS);
}

static uint8_t fast_rng(uint8_t s) {
    s ^= (uint8_t)(s << 3);
    s ^= (uint8_t)(s >> 5);
    s ^= (uint8_t)(s << 1);
    return s;
}

/* a = palette 0-3 for one 16x16 area (measured: the library packs it into the shadow byte). */
static void set_attr1(uint8_t bx, uint8_t by, uint8_t pal) {
    set_bkg_attribute_xy_nes16x16(bx, by, pal);
    /* The library only flags dirty rows from its own tile setters; force a full re-upload. */
    attribute_row_dirty = 0xFF;
    attribute_column_dirty = 0xFF;
}

static void set_attrs(uint8_t x, uint8_t y, uint8_t w, uint8_t h, const uint8_t *a) {
    uint8_t i, j;
    for (j = 0; j < h; j++)
        for (i = 0; i < w; i++) set_attr1((uint8_t)((x + i) & 15U), (uint8_t)(y + j), a[(w == 1U) ? j : i]);
}

/* One block column goes into ring slot (col & 15): 2 tiles wide, 26 tiles tall. */
static void draw_col(uint8_t col) {
    uint8_t r, base, slot_x;
    if (col >= WORLD_W) return;
    slot_x = (uint8_t)(col & (VIEW_W - 1U));
    for (r = 0; r < WORLD_H; r++) {
        base = (uint8_t)(MT_BASE + world[r][col] * 4U);
        tbuf[r * 4U + 0U] = base;
        tbuf[r * 4U + 1U] = (uint8_t)(base + 1U);
        tbuf[r * 4U + 2U] = (uint8_t)(base + 2U);
        tbuf[r * 4U + 3U] = (uint8_t)(base + 3U);
        abuf[r] = block_pal(world[r][col]);
    }
    set_bkg_tiles((uint8_t)(slot_x * 2U), 4, 2, 26, tbuf);
    set_attrs(slot_x, 2, 1, WORLD_H, abuf);
}

static void draw_cell(uint8_t col, uint8_t row) {
    uint8_t base = (uint8_t)(MT_BASE + world[row][col] * 4U);
    uint8_t slot_x = (uint8_t)(col & (VIEW_W - 1U));
    tbuf[0] = base;
    tbuf[1] = (uint8_t)(base + 1U);
    tbuf[2] = (uint8_t)(base + 2U);
    tbuf[3] = (uint8_t)(base + 3U);
    abuf[0] = block_pal(world[row][col]);
    set_bkg_tiles((uint8_t)(slot_x * 2U), (uint8_t)(4U + row * 2U), 2, 2, tbuf);
    set_attrs(slot_x, (uint8_t)(2U + row), 1, 1, abuf);
}

/* Fill a tile row range with the opaque dark tile and one attribute palette. */
static void fill_dark(uint8_t first_tile_row, uint8_t tile_rows, uint8_t pal) {
    uint8_t i, r;
    for (i = 0; i < 32U; i++) {
        tbuf[i] = 1;
        abuf[i] = pal;
    }
    for (r = 0; r < tile_rows; r++) {
        set_bkg_tiles(0, (uint8_t)(first_tile_row + r), 32, 1, tbuf);
    }
    for (r = 0; r < (uint8_t)((tile_rows + 1U) >> 1); r++) {
        set_attrs(0, (uint8_t)((first_tile_row >> 1) + r), 16, 1, abuf);
    }
}

static void put_str(uint8_t x, uint8_t y, const char *s) {
    uint8_t len = 0;
    while (s[len] != '\0' && (uint8_t)(x + len) < 32U) {
        tbuf[len] = (uint8_t)s[len];
        len++;
    }
    if (len > 0U) set_bkg_tiles(x, y, len, 1, tbuf);
}

static void fmt_u2(char *dst, uint8_t v) {
    if (v > 99U) v = 99U;
    dst[0] = (char)('0' + (v / 10U));
    dst[1] = (char)('0' + (v % 10U));
}

static const char *SLOT_TAGS[6] = {"[PICK]", "[DIRT]", "[WOOD]", "[STNE]", "[PLNK]", "[TRCH]"};

static void draw_hud(void) {
    char l0[33];
    char l1[33];
    uint8_t i, qty = 0;
    const char *pstr = (day_phase == 0U) ? "DAY" : ((day_phase == 1U) ? "DSK" : "NGT");

    for (i = 0; i < 32U; i++) {
        l0[i] = ' ';
        l1[i] = ' ';
    }
    l0[32] = '\0';
    l1[32] = '\0';
    for (i = 0; i < 6U; i++) l0[i] = SLOT_TAGS[slot][i];
    if (slot == SLOT_PICK) {
        l0[7] = 'L';
        l0[8] = 'V';
        l0[9] = (char)('0' + pick_lv);
    } else {
        if (slot == SLOT_DIRT) qty = inv_dirt;
        else if (slot == SLOT_WOOD) qty = inv_wood;
        else if (slot == SLOT_STNE) qty = inv_stne;
        else if (slot == SLOT_PLNK) qty = inv_plnk;
        else qty = inv_trch;
        l0[7] = 'X';
        fmt_u2(&l0[8], qty);
    }
    l0[28] = pstr[0];
    l0[29] = pstr[1];
    l0[30] = pstr[2];

    l1[0] = 'D';
    l1[1] = ':';
    fmt_u2(&l1[2], inv_dirt);
    l1[6] = 'W';
    l1[7] = ':';
    fmt_u2(&l1[8], inv_wood);
    l1[12] = 'S';
    l1[13] = ':';
    fmt_u2(&l1[14], inv_stne);
    l1[18] = 'P';
    l1[19] = ':';
    fmt_u2(&l1[20], inv_plnk);
    l1[24] = 'O';
    l1[25] = ':';
    fmt_u2(&l1[26], inv_ore);
    put_str(0, 0, l0);
    put_str(0, 1, l1);
}

static void show_hearts(void) {
    uint8_t i;
    for (i = 0; i < 3U; i++) {
        if (i < hearts) {
            set_sprite_tile((uint8_t)(OAM_HEART + i), SPR_HEART);
            set_sprite_prop((uint8_t)(OAM_HEART + i), OPAL_HEART);
            move_sprite((uint8_t)(OAM_HEART + i), (uint8_t)(96U + i * 10U + 8U), 24);
        } else {
            hide_sprite((uint8_t)(OAM_HEART + i));
        }
    }
}

static void hide_all_sprites(void) {
    uint8_t i;
    for (i = 0; i < 12U; i++) hide_sprite(i);
}

/* ---- world -------------------------------------------------------------- */

static void generate_world(void) {
    uint8_t x, y;
    uint8_t rng = 0x5AU;
    uint8_t h = 6;

    for (x = 0; x < WORLD_W; x++) {
        rng = fast_rng(rng);
        if (x > 9U && x < WORLD_W - 4U && (x & 3U) == 0U) {
            uint8_t r = rng & 3U;
            if (r == 0U && h > 5U) h--;
            else if (r == 1U && h < 7U) h++;
        }
        surf_y[x] = h;
        for (y = 0; y < WORLD_H; y++) {
            if (y < h) {
                world[y][x] = B_SKY;
            } else if (y == h) {
                world[y][x] = B_GRASS;
            } else if (y <= (uint8_t)(h + 1U)) {
                world[y][x] = B_DIRT;
            } else if (y == (WORLD_H - 1U)) {
                world[y][x] = B_BEDROCK;
            } else {
                rng = fast_rng(rng);
                world[y][x] = ((rng & 7U) == 0U) ? B_ORE : B_STONE;
            }
        }
    }
    for (x = 2; x < WORLD_W - 4U; x += 9) {
        uint8_t cy = (x & 2U) ? 1U : 2U;
        world[cy][x] = B_CLOUD;
        world[cy][x + 1U] = B_CLOUD;
    }
    /* Deterministic trees; the first stands right next to spawn. */
    for (x = 5; x < WORLD_W - 4U; x += 8) {
        uint8_t s0 = surf_y[x];
        world[s0 - 1U][x] = B_WOOD;
        world[s0 - 2U][x] = B_WOOD;
        world[s0 - 3U][x - 1U] = B_LEAVES;
        world[s0 - 3U][x] = B_LEAVES;
        world[s0 - 3U][x + 1U] = B_LEAVES;
        world[s0 - 4U][x] = B_LEAVES;
    }
}

/* ---- screens ------------------------------------------------------------ */

static void draw_title_screen(void) {
    uint8_t x, y, t;
    DISPLAY_OFF;
    hide_all_sprites();
    SHOW_BKG;
    fill_dark(0, 30, PAL_DIRT);
    /* Sky/ground diorama, 16x9 blocks. */
    for (y = 0; y < 9U; y++) {
        for (x = 0; x < VIEW_W; x++) {
            t = B_SKY;
            if (y == 1U && (x == 2U || x == 3U || x == 11U || x == 12U)) t = B_CLOUD;
            else if (y == 6U) t = B_GRASS;
            else if (y == 7U) t = B_DIRT;
            else if (y == 8U) t = ((x & 3U) == 1U) ? B_ORE : B_STONE;
            else if (y == 5U && (x == 3U || x == 12U)) t = B_WOOD;
            else if (y == 4U && (x == 3U || x == 12U)) t = B_WOOD;
            else if (y == 3U && (x >= 2U && x <= 4U)) t = B_LEAVES;
            else if (y == 3U && (x >= 11U && x <= 13U)) t = B_LEAVES;
            else if (y == 2U && (x == 3U || x == 12U)) t = B_LEAVES;
            else if (y == 5U && x == 8U) t = B_TORCH;
            else if (y == 5U && (x == 7U || x == 9U)) t = B_PLANKS;
            tbuf[x * 2U] = (uint8_t)(MT_BASE + t * 4U);
            tbuf[x * 2U + 1U] = (uint8_t)(MT_BASE + t * 4U + 1U);
            tbuf[32U + x * 2U] = (uint8_t)(MT_BASE + t * 4U + 2U);
            tbuf[32U + x * 2U + 1U] = (uint8_t)(MT_BASE + t * 4U + 3U);
            abuf[x] = block_pal(t);
        }
        set_bkg_tiles(0, (uint8_t)(y * 2U), 32, 2, tbuf);
        set_attrs(0, y, VIEW_W, 1, abuf);
    }
    put_str(9, 20, "BLOCKCRAFT '85");
    put_str(4, 22, "3D -> 2D NES DEMAKE");
    put_str(8, 24, "> PRESS START <");
    put_str(5, 26, "A:JUMP B:USE SEL:SLOT");
    put_str(6, 28, "DEMAKE EVERYTHING V1");
    SHOW_BKG;
    DISPLAY_ON;
}

static void draw_craft_line(uint8_t y, uint8_t sel, const char *s) {
    put_str(2, y, sel ? ">" : " ");
    put_str(4, y, s);
}

static void draw_craft_screen(void) {
    char buf[33];
    uint8_t i;
    for (i = 0; i < 32U; i++) buf[i] = ' ';
    buf[32] = '\0';
    put_str(0, 14, buf);
    put_str(0, 16, buf);
    put_str(0, 20, buf);
    put_str(6, 2, "=== POCKET CRAFT ===");
    put_str(6, 4, "RECIPES (2X2 GRID):");
    draw_craft_line(6, craft_cur == 0U, "1 WOOD  -> 4 PLNK");
    draw_craft_line(8, craft_cur == 1U, "1 WD+OR -> 4 TRCH");
    draw_craft_line(10, craft_cur == 2U, "3 STNE  -> PICK+2");
    buf[0] = 'W';
    buf[1] = ':';
    fmt_u2(&buf[2], inv_wood);
    buf[6] = 'O';
    buf[7] = ':';
    fmt_u2(&buf[8], inv_ore);
    buf[12] = 'S';
    buf[13] = ':';
    fmt_u2(&buf[14], inv_stne);
    buf[17] = '\0';
    put_str(6, 14, buf);
    for (i = 0; i < 32U; i++) buf[i] = ' ';
    buf[0] = 'P';
    buf[1] = ':';
    fmt_u2(&buf[2], inv_plnk);
    buf[6] = 'T';
    buf[7] = ':';
    fmt_u2(&buf[8], inv_trch);
    buf[12] = 'P';
    buf[13] = 'K';
    buf[14] = ':';
    buf[15] = 'L';
    buf[16] = (char)('0' + pick_lv);
    buf[17] = '\0';
    put_str(6, 16, buf);
    put_str(6, 20, craft_msg);
}

static void enter_craft_mode(void) {
    DISPLAY_OFF;
    hide_all_sprites();
    game_mode = MODE_CRAFT;
    fill_dark(0, 30, PAL_STONE);
    put_str(6, 24, "U/D:PICK  A:CRAFT");
    put_str(6, 26, "START/B:BACK TO GAME");
    draw_craft_screen();
    move_bkg(0, 0);
    DISPLAY_ON;
}

static void enter_play_mode(void) {
    uint8_t c, cam_mt;
    DISPLAY_OFF;
    game_mode = MODE_PLAY;
    cam_mt = (uint8_t)(cam_x >> 4);
    fill_dark(0, 4, PAL_STONE);
    draw_hud();
    for (c = 0; c < VIEW_W; c++) draw_col((uint8_t)(cam_mt + c));
    scroll_tile = cam_mt;
    move_bkg(0, 0);
    SHOW_BKG;
    SHOW_SPRITES;
    set_sprite_tile(OAM_SPLIT, SPR_SPLIT);
    set_sprite_prop(OAM_SPLIT, OPAL_HEART);
    move_sprite(OAM_SPLIT, 8, 24);
    show_hearts();
    DISPLAY_ON;
}

/* ---- gameplay ----------------------------------------------------------- */

static void get_target_tile(uint8_t *out_tx, uint8_t *out_ty) {
    int16_t ptx = (int16_t)((px + 4U) >> 4);
    int16_t pty = (int16_t)((py + 8) >> 4);
    int16_t tx = ptx;
    int16_t ty = pty;

    if (aim_dy == 0) {
        tx = ptx + facing;
    } else if (aim_dy < 0) {
        tx = ptx + facing;
        ty = pty - 1;
    } else {
        ty = pty + 1;
    }
    if (tx < 0) tx = 0;
    if (tx >= (int16_t)WORLD_W) tx = (int16_t)(WORLD_W - 1U);
    if (ty < 0) ty = 0;
    if (ty >= (int16_t)WORLD_H) ty = (int16_t)(WORLD_H - 1U);
    *out_tx = (uint8_t)tx;
    *out_ty = (uint8_t)ty;
}

static void do_use_item(void) {
    uint8_t tx, ty, t;
    get_target_tile(&tx, &ty);
    t = world[ty][tx];

    if (slot == SLOT_PICK) {
        if (slime_alive) {
            int16_t dx = (int16_t)sx - (int16_t)px;
            int16_t dy = (int16_t)((int16_t)surf_y[(sx + 8U) >> 4] * 16 - 8) - py;
            if (dx >= -22 && dx <= 22 && dy >= -14 && dy <= 14) {
                slime_alive = 0;
                if (inv_ore < 99U) inv_ore++;
                hide_sprite(OAM_SLIME);
                hide_sprite((uint8_t)(OAM_SLIME + 1U));
                sfx_craft();
                draw_hud();
                return;
            }
        }
        if (t != B_SKY && t != B_CLOUD && t != B_CAVE && t != B_BEDROCK) {
            if (t == B_GRASS || t == B_DIRT) {
                if (inv_dirt < 99U) inv_dirt++;
            } else if (t == B_WOOD || t == B_LEAVES) {
                if (inv_wood < 99U) inv_wood++;
            } else if (t == B_STONE) {
                if (inv_stne < 99U) inv_stne++;
            } else if (t == B_ORE) {
                if (inv_ore < 99U) inv_ore++;
                if (inv_stne < 99U) inv_stne++;
            } else if (t == B_PLANKS) {
                if (inv_plnk < 99U) inv_plnk++;
            } else if (t == B_TORCH) {
                if (inv_trch < 99U) inv_trch++;
            }
            if (mined_count < 255U) mined_count++;
            world[ty][tx] = (ty > surf_y[tx]) ? B_CAVE : B_SKY;
            draw_cell(tx, ty);
            sfx_crunch();
            draw_hud();
        }
    } else {
        uint8_t ptx = (uint8_t)((px + 4U) >> 4);
        uint8_t pty = (uint8_t)((py + 8) >> 4);
        if ((tx == ptx && ty == pty) || (t != B_SKY && t != B_CLOUD && t != B_CAVE)) return;
        if (slot == SLOT_DIRT && inv_dirt > 0U) {
            inv_dirt--;
            world[ty][tx] = B_DIRT;
        } else if (slot == SLOT_WOOD && inv_wood > 0U) {
            inv_wood--;
            world[ty][tx] = B_WOOD;
        } else if (slot == SLOT_STNE && inv_stne > 0U) {
            inv_stne--;
            world[ty][tx] = B_STONE;
        } else if (slot == SLOT_PLNK && inv_plnk > 0U) {
            inv_plnk--;
            world[ty][tx] = B_PLANKS;
        } else if (slot == SLOT_TRCH && inv_trch > 0U) {
            inv_trch--;
            world[ty][tx] = B_TORCH;
        } else {
            return;
        }
        draw_cell(tx, ty);
        if (placed_count < 255U) placed_count++;
        sfx_place();
        draw_hud();
    }
}

static void place_sprites(void) {
    uint8_t tx, ty;
    uint16_t rx;
    uint8_t ry, scx;

    scx = (uint8_t)(px - cam_x);
    move_sprite(OAM_HEAD, (uint8_t)(scx + 8U), (uint8_t)(HUD_PIX + py + 8));
    move_sprite(OAM_BODY, (uint8_t)(scx + 8U), (uint8_t)(HUD_PIX + py + 16));
    set_sprite_tile(OAM_HEAD, SPR_HEAD);
    set_sprite_tile(OAM_BODY, ((walk_anim >> 3) & 1U) ? SPR_BODY1 : SPR_BODY0);
    set_sprite_prop(OAM_HEAD, (uint8_t)(((facing < 0) ? S_FLIPX : 0U) | OPAL_MINER));
    set_sprite_prop(OAM_BODY, (uint8_t)(((facing < 0) ? S_FLIPX : 0U) | OPAL_MINER));

    get_target_tile(&tx, &ty);
    rx = (uint16_t)tx * 16U;
    ry = (uint8_t)(HUD_PIX + ty * 16U);
    if (rx >= cam_x && rx < (uint16_t)(cam_x + 256U)) {
        uint8_t sxr = (uint8_t)(rx - cam_x);
        uint8_t i;
        for (i = 0; i < 4U; i++) {
            uint8_t ox = (uint8_t)(sxr + ((i & 1U) ? 8U : 0U));
            uint8_t oy = (uint8_t)(ry + ((i & 2U) ? 8U : 0U));
            set_sprite_tile((uint8_t)(OAM_RET + i), SPR_RETICLE);
            set_sprite_prop((uint8_t)(OAM_RET + i),
                            (uint8_t)(OPAL_RETICLE | ((i & 1U) ? S_FLIPX : 0U) | ((i & 2U) ? S_FLIPY : 0U)));
            move_sprite((uint8_t)(OAM_RET + i), (uint8_t)(ox + 8U), (uint8_t)(oy + 8U));
        }
    } else {
        uint8_t i;
        for (i = 0; i < 4U; i++) hide_sprite((uint8_t)(OAM_RET + i));
    }

    if (slime_alive && sx >= cam_x && sx < (uint16_t)(cam_x + 240U)) {
        uint8_t sy = (uint8_t)(HUD_PIX + surf_y[(sx + 8U) >> 4] * 16U - 8U);
        uint8_t hop = (uint8_t)((frame_cnt >> 4) & 1U);
        uint8_t sxs = (uint8_t)(sx - cam_x);
        set_sprite_tile(OAM_SLIME, hop ? SPR_SLIME1 : SPR_SLIME0);
        set_sprite_tile((uint8_t)(OAM_SLIME + 1U), hop ? SPR_SLIME1 : SPR_SLIME0);
        set_sprite_prop(OAM_SLIME, OPAL_SLIME);
        set_sprite_prop((uint8_t)(OAM_SLIME + 1U), (uint8_t)(OPAL_SLIME | S_FLIPX));
        move_sprite(OAM_SLIME, (uint8_t)(sxs + 8U), (uint8_t)(sy + 8U));
        move_sprite((uint8_t)(OAM_SLIME + 1U), (uint8_t)(sxs + 16U), (uint8_t)(sy + 8U));
    } else {
        hide_sprite(OAM_SLIME);
        hide_sprite((uint8_t)(OAM_SLIME + 1U));
    }
}

static void update_play(uint8_t cur_pad, uint8_t pressed) {
    uint16_t new_px;
    int16_t new_py;
    uint8_t row_a, row_b, lx, rx;

    if (pressed & J_START) {
        craft_msg = "A:CRAFT  ST:PLAY    ";
        enter_craft_mode();
        return;
    }
    if (pressed & J_SELECT) {
        slot = (uint8_t)((slot + 1U) % 6U);
        sfx_select();
        draw_hud();
    }
    if (pressed & J_UP) {
        if (aim_dy > -1) aim_dy--;
    } else if (pressed & J_DOWN) {
        if (aim_dy < 1) aim_dy++;
    }

    /* Horizontal walk: 2 px per frame, collision on the two rows the body covers. */
    row_a = (uint8_t)(py >> 4);
    row_b = (uint8_t)((py + 15) >> 4);
    if (cur_pad & J_LEFT) {
        facing = -1;
        walk_anim++;
        if (px > 6U) {
            new_px = px - 2U;
            lx = (uint8_t)(new_px >> 4);
            if (!is_solid(world[row_a][lx]) && !is_solid(world[row_b][lx])) px = new_px;
        }
    } else if (cur_pad & J_RIGHT) {
        facing = 1;
        walk_anim++;
        if (px < (uint16_t)((WORLD_W - 1U) * 16U - 4U)) {
            new_px = px + 2U;
            rx = (uint8_t)((new_px + 7U) >> 4);
            if (!is_solid(world[row_a][rx]) && !is_solid(world[row_b][rx])) px = new_px;
        }
    }

    if ((pressed & J_A) && on_ground) {
        vy = -17;
        on_ground = 0;
        sfx_jump();
    }

    /* Gravity and vertical collision on the block grid. */
    if (vy < 14) vy++;
    new_py = py + (vy >> 2);
    if (new_py < 0) {
        new_py = 0;
        vy = 0;
    }
    lx = (uint8_t)((px + 1U) >> 4);
    rx = (uint8_t)((px + 6U) >> 4);
    if (vy >= 0) {
        uint8_t foot = (uint8_t)((new_py + 16) >> 4);
        if (foot < WORLD_H && (is_solid(world[foot][lx]) || is_solid(world[foot][rx]))) {
            py = (int16_t)(foot * 16U) - 16;
            vy = 0;
            on_ground = 1;
        } else {
            py = new_py;
            on_ground = 0;
        }
    } else {
        uint8_t head = (uint8_t)(new_py >> 4);
        if (is_solid(world[head][lx]) || is_solid(world[head][rx])) {
            py = (int16_t)((head + 1U) * 16U);
            vy = 0;
        } else {
            py = new_py;
        }
    }

    if (pressed & J_B) do_use_item();

    /* Block-snapped camera: stream one column per step. */
    {
        uint8_t cam_mt = (uint8_t)(cam_x >> 4);
        uint16_t scr = px - cam_x;
        if (scr > 176U && cam_mt < (uint8_t)(WORLD_W - VIEW_W)) {
            cam_mt++;
            draw_col((uint8_t)(cam_mt + VIEW_W - 1U));
        } else if (scr < 48U && cam_mt > 0U) {
            cam_mt--;
            draw_col(cam_mt);
        }
        cam_x = (uint16_t)cam_mt * 16U;
        scroll_tile = cam_mt;
    }

    /* Slime patrol and contact. */
    if (slime_alive) {
        if ((frame_cnt & 3U) == 0U) {
            uint16_t nsx = (slime_dir > 0) ? (sx + 1U) : (sx - 1U);
            uint8_t col = (uint8_t)((nsx + 8U) >> 4);
            if (col < 12U || col > 30U) slime_dir = (int8_t)(-slime_dir);
            else sx = nsx;
        }
        if (hurt_cd > 0U) {
            hurt_cd--;
        } else {
            int16_t dx = (int16_t)sx - (int16_t)px;
            int16_t dy = (int16_t)((int16_t)surf_y[(sx + 8U) >> 4] * 16 - 8) - py;
            if (dx >= -10 && dx <= 10 && dy >= -10 && dy <= 10 && hearts > 1U) {
                hearts--;
                hurt_cd = 60U;
                sfx_hurt();
                show_hearts();
            }
        }
    }

    day_tick++;
    if (day_tick >= DAY_FRAMES) {
        day_tick = 0;
        day_phase = (uint8_t)((day_phase + 1U) % 3U);
        pal_idx = 0;
        draw_hud();
    }
    player_tx = (uint8_t)(px >> 4);
    place_sprites();
}

static void update_craft(uint8_t pressed) {
    if (pressed & (J_START | J_B)) {
        enter_play_mode();
        return;
    }
    if (pressed & J_UP) {
        craft_cur = (craft_cur == 0U) ? 2U : (uint8_t)(craft_cur - 1U);
        draw_craft_screen();
    } else if (pressed & J_DOWN) {
        craft_cur = (uint8_t)((craft_cur + 1U) % 3U);
        draw_craft_screen();
    } else if (pressed & J_A) {
        if (craft_cur == 0U) {
            if (inv_wood >= 1U) {
                inv_wood--;
                inv_plnk = (inv_plnk <= 95U) ? (uint8_t)(inv_plnk + 4U) : 99U;
                craft_msg = "CRAFTED 4 PLANKS!     ";
                sfx_craft();
            } else {
                craft_msg = "NEED 1 WOOD!          ";
            }
        } else if (craft_cur == 1U) {
            if (inv_wood >= 1U && inv_ore >= 1U) {
                inv_wood--;
                inv_ore--;
                inv_trch = (inv_trch <= 95U) ? (uint8_t)(inv_trch + 4U) : 99U;
                craft_msg = "CRAFTED 4 TORCHES!    ";
                sfx_craft();
            } else {
                craft_msg = "NEED WOOD + ORE!      ";
            }
        } else {
            if (inv_stne >= 3U && pick_lv < 2U) {
                inv_stne = (uint8_t)(inv_stne - 3U);
                pick_lv = 2U;
                craft_msg = "STONE PICK READY!     ";
                sfx_craft();
            } else {
                craft_msg = "NEED 3 STONE!         ";
            }
        }
        draw_craft_screen();
    }
}

/* HUD split: wait for the sprite-0 hit flag to clear, then to rise, then scroll the world. */
static void hud_split(void) {
    uint16_t t = 0;
    while ((PPUSTATUS & 0x40) && ++t < SPLIT_TIMEOUT) {
    }
    t = 0;
    while (!(PPUSTATUS & 0x40) && ++t < SPLIT_TIMEOUT) {
    }
    if (PPUSTATUS & 0x40) sprite0_hits++;
    REG(PPU_SCROLL) = (uint8_t)cam_x;
    REG(PPU_SCROLL) = 0;
    move_bkg(0, 0);
}

void main(void) {
    uint8_t prev_pad = 0;
    uint8_t cur_pad, pressed;

    DISPLAY_OFF;
    apu_init();
    set_bkg_data(0, BG_TILE_COUNT, BG_TILES);
    set_sprite_data(0, SPR_TILE_COUNT, SPR_TILES);
    SPRITES_8x8;
    generate_world();
    px = 36U;
    py = (int16_t)((int16_t)surf_y[2] * 16 - 16);
    sx = 224U;
    pal_idx = 0;
    spr_idx = 0;
    draw_title_screen();

    while (1) {
        vsync();
        frame_cnt++;
        cur_pad = joypad();
        pressed = (uint8_t)(cur_pad & (uint8_t)(~prev_pad));
        prev_pad = cur_pad;
        pal_step();
        if (chime_timer > 0U) {
            chime_timer--;
            if (chime_timer == 0U) sfx_tone(84U, 0x9F);
        }

        if (game_mode == MODE_PLAY) hud_split();
        else move_bkg(0, 0);

        if (game_mode == MODE_TITLE) {
            if (pressed & (J_START | J_A)) {
                sfx_jump();
                enter_play_mode();
            }
        } else if (game_mode == MODE_PLAY) {
            update_play(cur_pad, pressed);
        } else {
            update_craft(pressed);
        }
    }
}
