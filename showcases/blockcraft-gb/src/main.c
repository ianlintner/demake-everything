#include <gb/gb.h>
#include <stdint.h>
#include "tiles.h"

/*
 * BLOCKCRAFT '89 — 3D Voxel Sandbox -> 2D Game Boy (DMG-01) Demake
 * Framework: Demake Everything (dmk)
 */

#define WORLD_W 64U
#define WORLD_H 16U
#define SPR_BASE 96U

#define OAM_PLAYER  0U
#define OAM_RETICLE 1U
#define OAM_SLIME   2U

enum Mode {
    MODE_TITLE = 0,
    MODE_PLAY  = 1,
    MODE_CRAFT = 2
};

enum Slot {
    SLOT_PICK = 0,
    SLOT_DIRT = 1,
    SLOT_WOOD = 2,
    SLOT_STNE = 3,
    SLOT_PLNK = 4,
    SLOT_TRCH = 5
};

static uint8_t world[WORLD_H][WORLD_W];
static uint8_t surf_y[WORLD_W];
static uint8_t row_buf[20];

static uint8_t game_mode = MODE_TITLE;
static uint8_t frame_cnt = 0;

/* Player state (pixel coords in world space) */
static uint16_t px = 32;
static int16_t py = 48;
static int8_t vy = 0;         /* quarter-pixels per frame */
static uint8_t on_ground = 0;
static int8_t facing = 1;     /* +1 right, -1 left */
static int8_t aim_dy = 0;     /* -1 up, 0 front, +1 down */
static uint8_t walk_anim = 0;
static uint8_t hearts = 3;
static uint8_t hurt_cd = 0;

/* Camera scroll X (pixels) */
static uint16_t cam_x = 0;
static uint8_t last_cam_tile = 255;

/* Inventory & crafting */
static uint8_t slot = SLOT_PICK;
static uint8_t pick_lv = 1;
static uint8_t inv_dirt = 2;
static uint8_t inv_wood = 1;
static uint8_t inv_stne = 0;
static uint8_t inv_ore  = 0;
static uint8_t inv_plnk = 0;
static uint8_t inv_trch = 0;
static uint8_t craft_cur = 0;
static const char *craft_msg = "A:CRAFT  ST:PLAY";

/* Day/Night cycle */
static uint16_t day_tick = 0;
static uint8_t day_phase = 0; /* 0=DAY, 1=DSK, 2=NGT */

/* Simple patrolling Slime mob */
static uint8_t slime_alive = 1;
static uint16_t sx = 184;
static int16_t sy = 48;
static int8_t slime_dir = -1;
static uint8_t slime_hop = 0;

static const char *SLOT_TAGS[6] = {
    "[PICK]", "[DIRT]", "[WOOD]", "[STNE]", "[PLNK]", "[TRCH]"
};

static void apu_init(void) {
    NR52_REG = 0x80U;
    NR50_REG = 0x77U;
    NR51_REG = 0x99U; /* Ch1 + Ch4 to L+R */
}

static void sfx_tone(uint16_t freq, uint8_t env, uint8_t sweep) {
    NR10_REG = sweep;
    NR11_REG = 0x80U;
    NR12_REG = env;
    NR13_REG = (uint8_t)(freq & 0xFFU);
    NR14_REG = (uint8_t)(0x80U | ((freq >> 8) & 0x07U));
}

static void sfx_crunch(void) {
    NR41_REG = 0x18U;
    NR42_REG = 0xD2U;
    NR43_REG = 0x45U;
    NR44_REG = 0xC0U;
}

static void sfx_jump(void) {
    sfx_tone(1100U, 0xB2U, 0x16U);
}

static void sfx_place(void) {
    sfx_tone(640U, 0xC1U, 0x00U);
}

static void sfx_craft(void) {
    sfx_tone(1400U, 0xD2U, 0x00U);
    vsync(); vsync(); vsync();
    sfx_tone(1760U, 0xD3U, 0x00U);
}

static void apply_day_palette(void) {
    if (game_mode != MODE_PLAY || day_phase == 0U) {
        BGP_REG = 0xE4U; /* Bright daylight */
    } else if (day_phase == 1U) {
        BGP_REG = 0xE9U; /* Warm dusk */
    } else {
        BGP_REG = 0xF9U; /* Deep night */
    }
    OBP0_REG = 0xE4U;
}

static uint8_t is_solid(uint8_t t) {
    return (t == T_GRASS || t == T_DIRT || t == T_STONE ||
            t == T_ORE || t == T_BEDROCK || t == T_WOOD ||
            t == T_LEAVES || t == T_PLANKS);
}

static uint8_t fast_rng(uint8_t s) {
    s ^= (uint8_t)(s << 3);
    s ^= (uint8_t)(s >> 5);
    s ^= (uint8_t)(s << 1);
    return s;
}

static void generate_world(void) {
    uint8_t x, y;
    uint8_t rng = 0x5AU;
    uint8_t h = 9;

    for (x = 0; x < WORLD_W; x++) {
        rng = fast_rng(rng);
        if (x > 9 && x < WORLD_W - 4 && (x & 3U) == 0U) {
            uint8_t r = rng & 3U;
            if (r == 0U && h > 7U) h--;
            else if (r == 1U && h < 10U) h++;
        }
        surf_y[x] = h;

        for (y = 0; y < WORLD_H; y++) {
            if (y < h) {
                world[y][x] = T_SKY;
            } else if (y == h) {
                world[y][x] = T_GRASS;
            } else if (y <= (uint8_t)(h + 2U)) {
                world[y][x] = T_DIRT;
            } else if (y == (WORLD_H - 1U)) {
                world[y][x] = T_BEDROCK;
            } else {
                rng = fast_rng(rng);
                world[y][x] = ((rng & 7U) == 0U) ? T_ORE : T_STONE;
            }
        }
    }

    /* Fluffy clouds */
    for (x = 2; x < WORLD_W - 4; x += 11) {
        uint8_t cy = (x & 2U) ? 1U : 2U;
        world[cy][x] = T_CLOUD;
        world[cy][x + 1U] = T_CLOUD;
    }

    /* Deterministic trees (first tree at x=8 right next to spawn!) */
    for (x = 8; x < WORLD_W - 4; x += 10) {
        uint8_t sy0 = surf_y[x];
        if (sy0 >= 6U) {
            world[sy0 - 1U][x] = T_WOOD;
            world[sy0 - 2U][x] = T_WOOD;
            world[sy0 - 3U][x] = T_WOOD;
            world[sy0 - 3U][x - 1U] = T_LEAVES;
            world[sy0 - 3U][x + 1U] = T_LEAVES;
            world[sy0 - 4U][x - 1U] = T_LEAVES;
            world[sy0 - 4U][x]     = T_LEAVES;
            world[sy0 - 4U][x + 1U] = T_LEAVES;
        }
    }
}

static void put_bkg_str(uint8_t x, uint8_t y, const char *s) {
    uint8_t len = 0;
    while (s[len] != '\0' && (uint8_t)(x + len) < 20U) {
        row_buf[len] = (uint8_t)s[len];
        len++;
    }
    if (len > 0U) {
        set_bkg_tiles(x, y, len, 1, row_buf);
    }
}

static void put_win_str(uint8_t x, uint8_t y, const char *s) {
    uint8_t len = 0;
    while (s[len] != '\0' && (uint8_t)(x + len) < 20U) {
        row_buf[len] = (uint8_t)s[len];
        len++;
    }
    if (len > 0U) {
        set_win_tiles(x, y, len, 1, row_buf);
    }
}

static void fmt_u2(char *dst, uint8_t v) {
    if (v > 99U) v = 99U;
    dst[0] = (char)('0' + (v / 10U));
    dst[1] = (char)('0' + (v % 10U));
}

static void draw_column(uint8_t wx) {
    uint8_t col_tiles[WORLD_H];
    uint8_t y;
    if (wx >= WORLD_W) return;
    for (y = 0; y < WORLD_H; y++) {
        col_tiles[y] = world[y][wx];
    }
    set_bkg_tiles((uint8_t)(wx & 31U), 0, 1, WORLD_H, col_tiles);
}

static void draw_visible_world(void) {
    uint8_t start_col = (uint8_t)(cam_x >> 3);
    uint8_t i;
    for (i = 0; i < 22U; i++) {
        if ((uint8_t)(start_col + i) < WORLD_W) {
            draw_column((uint8_t)(start_col + i));
        }
    }
    last_cam_tile = start_col;
}

static void draw_hud(void) {
    uint8_t i;
    char line0[21];
    char line1[21];
    uint8_t qty = 0;
    const char *pstr = (day_phase == 0U) ? "DAY" : ((day_phase == 1U) ? "DSK" : "NGT");

    for (i = 0; i < 20U; i++) { line0[i] = ' '; line1[i] = ' '; }
    line0[20] = '\0';
    line1[20] = '\0';

    /* Active hotbar tag at 0..5 */
    for (i = 0; i < 6U; i++) line0[i] = SLOT_TAGS[slot][i];

    if (slot == SLOT_PICK) {
        line0[6] = 'L'; line0[7] = 'V'; line0[8] = (char)('0' + pick_lv);
    } else {
        if (slot == SLOT_DIRT) qty = inv_dirt;
        else if (slot == SLOT_WOOD) qty = inv_wood;
        else if (slot == SLOT_STNE) qty = inv_stne;
        else if (slot == SLOT_PLNK) qty = inv_plnk;
        else qty = inv_trch;
        line0[6] = 'X';
        fmt_u2(&line0[7], qty);
    }

    /* Day phase at 16..18 */
    line0[16] = pstr[0];
    line0[17] = pstr[1];
    line0[18] = pstr[2];

    /* Resource counts row 1 */
    line1[0] = 'D'; line1[1] = ':'; fmt_u2(&line1[2], inv_dirt);
    line1[5] = 'W'; line1[6] = ':'; fmt_u2(&line1[7], inv_wood);
    line1[10] = 'S'; line1[11] = ':'; fmt_u2(&line1[12], inv_stne);
    line1[15] = 'P'; line1[16] = ':'; fmt_u2(&line1[17], inv_plnk);

    put_win_str(0, 0, line0);
    put_win_str(0, 1, line1);

    /* Pixel heart icons at cols 11..13 of HUD row 0 */
    for (i = 0; i < 3U; i++) {
        uint8_t ht = (i < hearts) ? T_HEART : (uint8_t)' ';
        set_win_tile_xy((uint8_t)(11U + i), 0, ht);
    }
}

static void safe_display_off(void) {
    if (LCDC_REG & LCDCF_ON) {
        vsync();
        DISPLAY_OFF;
    }
}

static void draw_title_screen(void) {
    uint8_t x, y;
    safe_display_off();
    HIDE_WIN;
    HIDE_SPRITES;
    SCX_REG = 0;
    SCY_REG = 0;
    BGP_REG = 0xE4U;

    /* Mini 2D voxel diorama background across all 20x18 tiles */
    for (y = 0; y < 18U; y++) {
        for (x = 0; x < 20U; x++) {
            uint8_t t = T_SKY;
            if (y == 1U && (x == 2U || x == 3U || x == 15U || x == 16U)) t = T_CLOUD;
            else if (y == 6U) t = T_GRASS;
            else if (y == 7U) t = T_DIRT;
            else if (y == 8U) t = ((x & 3U) == 1U) ? T_ORE : T_STONE;
            else if (y >= 9U) t = (uint8_t)' '; /* dark solid UI panel */
            row_buf[x] = t;
        }
        set_bkg_tiles(0, y, 20, 1, row_buf);
    }
    /* Two miniature pixel-art trees + torch on the diorama */
    set_bkg_tile_xy(3, 5, T_WOOD);   set_bkg_tile_xy(3, 4, T_WOOD);
    set_bkg_tile_xy(2, 3, T_LEAVES); set_bkg_tile_xy(3, 3, T_LEAVES); set_bkg_tile_xy(4, 3, T_LEAVES);
    set_bkg_tile_xy(3, 2, T_LEAVES);
    set_bkg_tile_xy(16, 5, T_WOOD);  set_bkg_tile_xy(16, 4, T_WOOD);
    set_bkg_tile_xy(15, 3, T_LEAVES); set_bkg_tile_xy(16, 3, T_LEAVES); set_bkg_tile_xy(17, 3, T_LEAVES);
    set_bkg_tile_xy(16, 2, T_LEAVES);
    set_bkg_tile_xy(10, 5, T_PLANKS); set_bkg_tile_xy(11, 5, T_PLANKS); set_bkg_tile_xy(10, 4, T_TORCH);

    /* Dark crisp banner text in lower half */
    put_bkg_str(0, 9,  "====================");
    put_bkg_str(0, 10, "  BLOCKCRAFT '89    ");
    put_bkg_str(0, 11, " 3D -> 2D DMG DEMAKE");
    put_bkg_str(0, 12, "====================");
    put_bkg_str(0, 14, "   > PRESS START <  ");
    put_bkg_str(0, 16, "A:JMP B:USE SEL:SLOT");
    put_bkg_str(0, 17, "DEMAKE EVERYTHING V1");

    SHOW_BKG;
    DISPLAY_ON;
}

static void draw_craft_screen(void) {
    uint8_t y, i;
    char buf[21];
    vsync();
    DISPLAY_OFF;
    HIDE_WIN;
    HIDE_SPRITES;
    SCX_REG = 0;
    SCY_REG = 0;
    BGP_REG = 0xE4U;

    for (i = 0; i < 20U; i++) row_buf[i] = (uint8_t)' ';
    for (y = 0; y < 18U; y++) {
        set_bkg_tiles(0, y, 20, 1, row_buf);
    }

    put_bkg_str(0, 0,  "=== POCKET CRAFT ===");
    put_bkg_str(0, 2,  "RECIPES (2X2 GRID):");

    put_bkg_str(0, 4,  (craft_cur == 0U) ? "> 1 WOOD  -> 4 PLNK" : "  1 WOOD  -> 4 PLNK");
    put_bkg_str(0, 6,  (craft_cur == 1U) ? "> 1 WD+OR -> 4 TRCH" : "  1 WD+OR -> 4 TRCH");
    put_bkg_str(0, 8,  (craft_cur == 2U) ? "> 3 STNE  -> PICK+2" : "  3 STNE  -> PICK+2");

    put_bkg_str(0, 10, "--------------------");

    for (i = 0; i < 20U; i++) buf[i] = ' ';
    buf[20] = '\0';
    buf[0] = 'W'; buf[1] = ':'; fmt_u2(&buf[2], inv_wood);
    buf[6] = 'O'; buf[7] = ':'; fmt_u2(&buf[8], inv_ore);
    buf[12] = 'S'; buf[13] = ':'; fmt_u2(&buf[14], inv_stne);
    put_bkg_str(0, 11, buf);

    for (i = 0; i < 20U; i++) buf[i] = ' ';
    buf[20] = '\0';
    buf[0] = 'P'; buf[1] = ':'; fmt_u2(&buf[2], inv_plnk);
    buf[6] = 'T'; buf[7] = ':'; fmt_u2(&buf[8], inv_trch);
    buf[12] = 'P'; buf[13] = 'K'; buf[14] = ':'; buf[15] = 'L'; buf[16] = (char)('0' + pick_lv);
    put_bkg_str(0, 12, buf);

    put_bkg_str(0, 14, craft_msg);
    put_bkg_str(0, 16, "U/D:PICK  A:CRAFT");
    put_bkg_str(0, 17, "START/B:BACK TO GAME");

    SHOW_BKG;
    DISPLAY_ON;
}

static void enter_play_mode(void) {
    vsync();
    DISPLAY_OFF;
    game_mode = MODE_PLAY;
    apply_day_palette();
    draw_visible_world();
    SCX_REG = (uint8_t)cam_x;
    SCY_REG = 0;
    move_win(7, 128);
    draw_hud();
    SHOW_BKG;
    SHOW_WIN;
    SHOW_SPRITES;
    DISPLAY_ON;
}

static void get_target_tile(uint8_t *out_tx, uint8_t *out_ty) {
    int16_t ptx = (int16_t)((px + 4U) >> 3);
    int16_t pty = (int16_t)((py + 4) >> 3);
    int16_t tx = ptx;
    int16_t ty = pty;

    if (aim_dy == 0) {
        tx = ptx + facing;
    } else if (aim_dy < 0) {
        tx = ptx + facing;
        ty = pty - 1;
    } else {
        tx = ptx;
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
        /* Bonk slime if nearby */
        if (slime_alive) {
            int16_t dx = (int16_t)sx - (int16_t)px;
            int16_t dy = sy - py;
            if (dx >= -14 && dx <= 14 && dy >= -12 && dy <= 12) {
                slime_alive = 0;
                inv_ore++;
                move_sprite(OAM_SLIME, 0, 0);
                sfx_craft();
                draw_hud();
                return;
            }
        }
        /* Mine block */
        if (t != T_SKY && t != T_CLOUD && t != T_CAVE_BG && t != T_BEDROCK) {
            if (t == T_GRASS || t == T_DIRT) { if (inv_dirt < 99U) inv_dirt++; }
            else if (t == T_WOOD || t == T_LEAVES) { if (inv_wood < 99U) inv_wood++; }
            else if (t == T_STONE) { if (inv_stne < 99U) inv_stne++; }
            else if (t == T_ORE) { if (inv_ore < 99U) inv_ore++; if (inv_stne < 99U) inv_stne++; }
            else if (t == T_PLANKS) { if (inv_plnk < 99U) inv_plnk++; }
            else if (t == T_TORCH) { if (inv_trch < 99U) inv_trch++; }

            world[ty][tx] = (ty > surf_y[tx]) ? T_CAVE_BG : T_SKY;
            set_bkg_tile_xy((uint8_t)(tx & 31U), ty, world[ty][tx]);
            sfx_crunch();
            draw_hud();
        }
    } else {
        /* Place block into empty tile (don't suffocate player!) */
        uint8_t ptx = (uint8_t)((px + 4U) >> 3);
        uint8_t pty = (uint8_t)((py + 4) >> 3);
        if ((tx == ptx && ty == pty) || (t != T_SKY && t != T_CLOUD && t != T_CAVE_BG)) {
            return;
        }
        if (slot == SLOT_DIRT && inv_dirt > 0U) {
            inv_dirt--; world[ty][tx] = T_DIRT;
        } else if (slot == SLOT_WOOD && inv_wood > 0U) {
            inv_wood--; world[ty][tx] = T_WOOD;
        } else if (slot == SLOT_STNE && inv_stne > 0U) {
            inv_stne--; world[ty][tx] = T_STONE;
        } else if (slot == SLOT_PLNK && inv_plnk > 0U) {
            inv_plnk--; world[ty][tx] = T_PLANKS;
        } else if (slot == SLOT_TRCH && inv_trch > 0U) {
            inv_trch--; world[ty][tx] = T_TORCH;
        } else {
            return;
        }
        set_bkg_tile_xy((uint8_t)(tx & 31U), ty, world[ty][tx]);
        sfx_place();
        draw_hud();
    }
}

static void update_play(uint8_t cur_pad, uint8_t pressed) {
    uint8_t tx, ty;
    uint16_t new_px;
    int16_t new_py;
    uint8_t col_x, row_y;

    if (pressed & J_START) {
        craft_msg = "A:CRAFT  ST:PLAY";
        game_mode = MODE_CRAFT;
        draw_craft_screen();
        return;
    }

    if (pressed & J_SELECT) {
        slot = (uint8_t)((slot + 1U) % 6U);
        sfx_tone(1480U, 0x91U, 0x00U);
        draw_hud();
    }

    if (pressed & J_UP) {
        if (aim_dy > -1) aim_dy--;
    } else if (pressed & J_DOWN) {
        if (aim_dy < 1) aim_dy++;
    }

    /* Horizontal walk + collision */
    if (cur_pad & J_LEFT) {
        facing = -1;
        walk_anim++;
        if (px > 4U) {
            new_px = px - 1U;
            col_x = (uint8_t)((new_px + 1U) >> 3);
            row_y = (uint8_t)((py + 4) >> 3);
            if (!is_solid(world[row_y][col_x])) {
                px = new_px;
            }
        }
    } else if (cur_pad & J_RIGHT) {
        facing = 1;
        walk_anim++;
        if (px < (uint16_t)((WORLD_W - 2U) * 8U)) {
            new_px = px + 1U;
            col_x = (uint8_t)((new_px + 6U) >> 3);
            row_y = (uint8_t)((py + 4) >> 3);
            if (!is_solid(world[row_y][col_x])) {
                px = new_px;
            }
        }
    }

    /* Jump */
    if ((pressed & J_A) && on_ground) {
        vy = -14;
        on_ground = 0;
        sfx_jump();
    }

    /* Gravity & vertical collision */
    if (vy < 12) vy++;
    new_py = py + (vy >> 2);
    if (new_py < 0) { new_py = 0; vy = 0; }

    if (vy >= 0) {
        uint8_t foot_y = (uint8_t)((new_py + 8) >> 3);
        uint8_t lx = (uint8_t)((px + 2U) >> 3);
        uint8_t rx = (uint8_t)((px + 5U) >> 3);
        if (foot_y < WORLD_H && (is_solid(world[foot_y][lx]) || is_solid(world[foot_y][rx]))) {
            py = (int16_t)(foot_y * 8U) - 8;
            vy = 0;
            on_ground = 1;
        } else {
            py = new_py;
            on_ground = 0;
        }
    } else {
        uint8_t head_y = (uint8_t)(new_py >> 3);
        uint8_t lx = (uint8_t)((px + 2U) >> 3);
        uint8_t rx = (uint8_t)((px + 5U) >> 3);
        if (is_solid(world[head_y][lx]) || is_solid(world[head_y][rx])) {
            py = (int16_t)((head_y + 1U) * 8U);
            vy = 0;
        } else {
            py = new_py;
        }
    }

    /* Action button: mine or place */
    if (pressed & J_B) {
        do_use_item();
    }

    /* Smooth camera scroll + column streaming */
    if (px > 72U) {
        cam_x = px - 72U;
        if (cam_x > (uint16_t)((WORLD_W - 20U) * 8U)) {
            cam_x = (uint16_t)((WORLD_W - 20U) * 8U);
        }
    } else {
        cam_x = 0;
    }
    SCX_REG = (uint8_t)cam_x;
    {
        uint8_t cam_tile = (uint8_t)(cam_x >> 3);
        if (cam_tile != last_cam_tile) {
            if (cam_tile > last_cam_tile) {
                draw_column((uint8_t)(cam_tile + 20U));
            } else {
                draw_column(cam_tile);
            }
            last_cam_tile = cam_tile;
        }
    }

    /* Update patrolling Slime */
    if (slime_alive) {
        if ((frame_cnt & 3U) == 0U) {
            uint16_t nsx = (slime_dir > 0) ? (sx + 1U) : (sx - 1U);
            uint8_t scx = (uint8_t)((nsx + 4U) >> 3);
            if (scx < 14U || scx > 34U) {
                slime_dir = (int8_t)(-slime_dir);
            } else {
                sx = nsx;
                sy = (int16_t)((surf_y[scx] - 1U) * 8U);
            }
        }
        slime_hop = (uint8_t)((frame_cnt >> 4) & 1U);
        if (sx >= cam_x && sx < (uint16_t)(cam_x + 160U)) {
            set_sprite_tile(OAM_SLIME, (uint8_t)(SPR_BASE + (slime_hop ? SPR_SLIME_1 : SPR_SLIME_0)));
            move_sprite(OAM_SLIME, (uint8_t)(sx - cam_x + 8U), (uint8_t)(sy + 16));
        } else {
            move_sprite(OAM_SLIME, 0, 0);
        }
        if (hurt_cd > 0U) hurt_cd--;
        else {
            int16_t dx = (int16_t)sx - (int16_t)px;
            int16_t dy = sy - py;
            if (dx >= -6 && dx <= 6 && dy >= -6 && dy <= 6 && hearts > 1U) {
                hearts--;
                hurt_cd = 60U;
                sfx_tone(450U, 0xE2U, 0x00U);
                draw_hud();
            }
        }
    }

    /* Day/Night cycle */
    day_tick++;
    if (day_tick >= 900U) {
        day_tick = 0;
        day_phase = (uint8_t)((day_phase + 1U) % 3U);
        apply_day_palette();
        draw_hud();
    }

    /* Update Player OAM sprite */
    set_sprite_tile(OAM_PLAYER, (uint8_t)(SPR_BASE + (((walk_anim >> 3) & 1U) ? SPR_PLAYER_1 : SPR_PLAYER_0)));
    set_sprite_prop(OAM_PLAYER, (facing < 0) ? S_FLIPX : 0U);
    move_sprite(OAM_PLAYER, (uint8_t)(px - cam_x + 8U), (uint8_t)(py + 16));

    /* Update Target Reticle OAM sprite */
    get_target_tile(&tx, &ty);
    {
        uint16_t rx = (uint16_t)tx * 8U;
        uint8_t ry = (uint8_t)(ty * 8U);
        if (rx >= cam_x && rx < (uint16_t)(cam_x + 160U) && ry < 128U) {
            set_sprite_tile(OAM_RETICLE, (uint8_t)(SPR_BASE + SPR_RETICLE));
            move_sprite(OAM_RETICLE, (uint8_t)(rx - cam_x + 8U), (uint8_t)(ry + 16U));
        } else {
            move_sprite(OAM_RETICLE, 0, 0);
        }
    }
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
                craft_msg = "CRAFTED 4 PLANKS!";
                sfx_craft();
            } else {
                craft_msg = "NEED 1 WOOD!";
            }
        } else if (craft_cur == 1U) {
            if (inv_wood >= 1U && inv_ore >= 1U) {
                inv_wood--; inv_ore--;
                inv_trch = (inv_trch <= 95U) ? (uint8_t)(inv_trch + 4U) : 99U;
                craft_msg = "CRAFTED 4 TORCHES!";
                sfx_craft();
            } else {
                craft_msg = "NEED WOOD + ORE!";
            }
        } else {
            if (inv_stne >= 3U && pick_lv < 2U) {
                inv_stne = (uint8_t)(inv_stne - 3U);
                pick_lv = 2U;
                craft_msg = "STONE PICK READY!";
                sfx_craft();
            } else {
                craft_msg = "NEED 3 STONE!";
            }
        }
        draw_craft_screen();
    }
}

void main(void) {
    uint8_t prev_pad = 0;
    uint8_t cur_pad = 0;
    uint8_t pressed = 0;

    DISPLAY_OFF;
    apu_init();
    set_bkg_data(0, BG_TILE_COUNT, BG_TILES);
    set_sprite_data(SPR_BASE, SPR_TILE_COUNT, SPR_TILES);
    SPRITES_8x8;

    generate_world();
    px = 32U;
    py = (int16_t)((surf_y[4] - 1U) * 8U);
    sx = 176U;
    sy = (int16_t)((surf_y[22] - 1U) * 8U);

    draw_title_screen();
    sfx_craft();

    while (1) {
        vsync();
        frame_cnt++;
        cur_pad = joypad();
        pressed = (uint8_t)(cur_pad & (uint8_t)(~prev_pad));
        prev_pad = cur_pad;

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
