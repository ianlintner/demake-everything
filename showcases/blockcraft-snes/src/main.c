/*---------------------------------------------------------------------------------
    BLOCKCRAFT '93 - 3D voxel sandbox survival demaked to a 16-bit SNES cartridge
    Framework: Demake Everything (dmk) / Toolchain: PVSnesLib (816-tcc + WLA-DX)

    Mode 1:  BG1 = 64x32 world of 16x16 blocks (4bpp, 4 palettes)
             BG2 = half-speed parallax mountains + clouds
             BG3 = 2bpp high-priority HUD / menus
             OBJ = miner, zombies, slimes, crack overlay, reticle, hotbar icons
---------------------------------------------------------------------------------*/
#include <snes.h>
#include "assets.h"

extern char blocks_pic, blocks_pic_end;
extern char far_pic, far_pic_end;
extern char far_map, far_map_end;
extern char hud_pic, hud_pic_end;
extern char sprites_pic, sprites_pic_end;
extern char pal_day, pal_dusk1, pal_dusk2, pal_night, pal_dawn1, pal_dawn2;
extern char SOUNDBANK__;

#define WORLD_W 64
#define WORLD_H 32
#define WORLD_PX_W 1024
#define WORLD_PX_H 512

#define VRAM_BG1_MAP 0x0000
#define VRAM_BG2_MAP 0x0800
#define VRAM_BG3_MAP 0x0C00
#define VRAM_BG3_GFX 0x1000
#define VRAM_BG1_GFX 0x2000
#define VRAM_BG2_GFX 0x3000
#define VRAM_OBJ_GFX 0x4000

#define HUD_ATTR(pal) (0x2000 | ((pal) << 10))

#define ST_TITLE 0
#define ST_PLAY 1
#define ST_CRAFT 2
#define ST_PAUSE 3
#define ST_DEAD 4

#define MAX_MOBS 3
#define MOB_NONE 0
#define MOB_ZOMBIE 1
#define MOB_SLIME 2

#define DAY_LEN 7200
#define NUM_RECIPES 12

/* ---------------------------------------------------------------------- state */
u8 world[WORLD_W * WORLD_H];
u8 surface[WORLD_W];
u16 bg1map[2048];
u16 hud[1024];
u8 hud_dirty;

u16 vq_addr[24];
u16 vq_val[24];
u8 vq_len;

u8 state;
u16 frame;
u16 pad, pad_prev, pressed;
u16 seed;

s16 px, py;          /* player top-left in world pixels (16x32 box) */
s16 px16, py16;      /* 1/16 pixel accumulators */
s16 vy;              /* 1/16 px per frame */
u8 on_ground;
u8 facing;           /* 0 right, 1 left */
u8 walk_anim;
u8 aim;              /* 0..5 aim slot */
s16 fall_start;
u8 hp;
u8 hurt_cd;
u16 regen_tick;
s16 spawn_x, spawn_y;

s16 cam_x, cam_y;

u8 inv[NUM_ITEMS];
u8 hotbar[9];
u8 sel;

s16 mine_x, mine_y;
u16 mine_prog;
u8 mine_anim;

u16 day_tick;
u8 day_count;
u8 phase, last_phase;
u8 pal_dirty;

u8 msg_timer;

u8 craft_cur;

u8 mob_type[MAX_MOBS];
s16 mob_x[MAX_MOBS], mob_y[MAX_MOBS], mob_vy[MAX_MOBS];
u8 mob_hp[MAX_MOBS], mob_dir[MAX_MOBS], mob_cd[MAX_MOBS], mob_ground[MAX_MOBS];
u16 spawn_timer;

u8 snd_ok;

char numbuf[8];
u8 save_hdr[32];

/* Recipes: out, out_n, a, an, b, bn, station (0 hand, 1 table, 2 furnace) */
const u8 rc_out[NUM_RECIPES] = {I_PLANK, I_STICK, I_TABLE, I_TORCH, I_WPICK, I_SPICK, I_SWORD, I_FURNACE, I_IPICK, I_DPICK, I_INGOT, I_GLASS};
const u8 rc_outn[NUM_RECIPES] = {4, 4, 1, 4, 1, 1, 1, 1, 1, 1, 1, 1};
const u8 rc_a[NUM_RECIPES] = {I_LOG, I_PLANK, I_PLANK, I_COAL, I_PLANK, I_COBBLE, I_COBBLE, I_COBBLE, I_INGOT, I_DIAMOND, I_IRON, I_SAND};
const u8 rc_an[NUM_RECIPES] = {1, 2, 4, 1, 3, 3, 2, 8, 3, 3, 1, 1};
const u8 rc_b[NUM_RECIPES] = {0, 0, 0, I_STICK, I_STICK, I_STICK, I_STICK, 0, I_STICK, I_STICK, I_COAL, I_COAL};
const u8 rc_bn[NUM_RECIPES] = {0, 0, 0, 1, 2, 2, 1, 0, 2, 2, 1, 1};
const u8 rc_st[NUM_RECIPES] = {0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 2, 2};

const s16 aim_dx[6] = {0, 1, 1, 1, 1, 0};
const s16 aim_dy[6] = {-2, -2, -1, 0, 1, 1};
const u8 tool_speed[5] = {2, 3, 4, 6, 8};
const u16 crack_cell[4] = {CELL_CRACK0, CELL_CRACK1, CELL_CRACK2, CELL_CRACK3};

/* ---------------------------------------------------------------------- utils */
void sfx(u8 id)
{
    if (snd_ok)
        spcEffect(4, id, 15 * 16 + 8);
}

char *num(u16 v)
{
    u8 i = 6;
    numbuf[7] = 0;
    numbuf[i] = '0' + (v % 10);
    v /= 10;
    while (v && i > 0)
    {
        i--;
        numbuf[i] = '0' + (v % 10);
        v /= 10;
    }
    return &numbuf[i];
}

char *num2(u8 v)
{
    numbuf[0] = '0' + (v / 10) % 10;
    numbuf[1] = '0' + (v % 10);
    numbuf[2] = 0;
    return numbuf;
}

void hud_put(u16 x, u16 y, char *s, u8 pal, u8 panel)
{
    u16 i;
    u8 c;
    i = (y << 5) + x;
    while (*s && x < 32)
    {
        c = *s++;
        if (c >= 'a' && c <= 'z')
            c -= 32;
        if (c < 32 || c > 95)
            c = 32;
        hud[i++] = (panel ? c + 64 : c) | HUD_ATTR(pal);
        x++;
    }
    hud_dirty = 1;
}

void hud_fill(u16 x, u16 y, u16 w, u16 h, u16 tile)
{
    u16 r, c;
    for (r = y; r < y + h; r++)
        for (c = x; c < x + w; c++)
            hud[(r << 5) + c] = tile;
    hud_dirty = 1;
}

void hud_clear(void)
{
    hud_fill(0, 0, 32, 32, 0);
}

void hud_panel(u16 x, u16 y, u16 w, u16 h)
{
    u16 r, c;
    u16 a = HUD_ATTR(7);
    for (r = y; r < y + h; r++)
    {
        for (c = x; c < x + w; c++)
        {
            u16 t = HUD_PANEL;
            if (r == y)
                t = (c == x) ? HUD_B_TL : ((c == x + w - 1) ? HUD_B_TR : HUD_B_T);
            else if (r == y + h - 1)
                t = (c == x) ? HUD_B_BL : ((c == x + w - 1) ? HUD_B_BR : HUD_B_B);
            else if (c == x)
                t = HUD_B_L;
            else if (c == x + w - 1)
                t = HUD_B_R;
            hud[(r << 5) + c] = t | a;
        }
    }
    hud_dirty = 1;
}

void message(char *s, u8 pal)
{
    u16 len = 0;
    char *p = s;
    while (*p++)
        len++;
    hud_fill(0, 5, 32, 1, 0);
    hud_put(16 - (len >> 1), 5, s, pal, 0);
    msg_timer = 120;
}

/* ---------------------------------------------------------------------- world */
u16 map_index(u16 x, u16 y)
{
    return ((x & 32) ? 1024 : 0) + (y << 5) + (x & 31);
}

u8 get_block(s16 x, s16 y)
{
    if (x < 0 || x >= WORLD_W || y >= WORLD_H)
        return B_BEDROCK;
    if (y < 0)
        return B_AIR;
    return world[(y << 6) + x];
}

u8 solid_px(s16 x, s16 y)
{
    if (x < 0 || x >= WORLD_PX_W || y >= WORLD_PX_H)
        return 1;
    if (y < 0)
        return 0;
    return block_solid[world[((y >> 4) << 6) + (x >> 4)]];
}

void set_block(u16 x, u16 y, u8 b)
{
    u16 mi;
    world[(y << 6) + x] = b;
    mi = map_index(x, y);
    bg1map[mi] = block_tile[b];
    if (vq_len < 24)
    {
        vq_addr[vq_len] = VRAM_BG1_MAP + mi;
        vq_val[vq_len] = bg1map[mi];
        vq_len++;
    }
}

u8 empty_for(u16 x, u16 y)
{
    return (y > surface[x]) ? B_CAVE : B_AIR;
}

void settle_sand(u16 x, s16 y)
{
    /* sand at (x,y) falls while the block beneath is not solid */
    while (y >= 0 && world[(y << 6) + x] == B_SAND)
    {
        s16 ny = y;
        while (ny + 1 < WORLD_H && !block_solid[world[((ny + 1) << 6) + x]])
            ny++;
        if (ny == y)
            break;
        set_block(x, y, empty_for(x, y));
        set_block(x, ny, B_SAND);
        y--;
    }
}

void carve(s16 x, s16 y)
{
    u8 b;
    if (x < 1 || x >= WORLD_W - 1 || y < 1 || y >= WORLD_H - 2)
        return;
    b = world[(y << 6) + x];
    if (b == B_BEDROCK)
        return;
    world[(y << 6) + x] = (y > surface[x]) ? B_CAVE : B_AIR;
}

void generate_world(u16 s)
{
    u16 x, y, i, r;
    s16 h, cx, cy, best, bestx;
    srand(s);
    h = 11;
    for (x = 0; x < WORLD_W; x++)
    {
        if ((x % 3) == 0 && x > 2)
        {
            r = rand() % 5;
            if (r == 0 && h > 8)
                h--;
            else if (r == 1 && h < 15)
                h++;
            else if (r == 2 && h < 14 && x > 40)
                h++;
        }
        surface[x] = h;
        for (y = 0; y < WORLD_H; y++)
        {
            u8 b;
            if (y < h)
                b = B_AIR;
            else if (y == h)
                b = B_GRASS;
            else if (y <= h + 3)
                b = B_DIRT;
            else if (y == WORLD_H - 1 || (y == WORLD_H - 2 && (rand() & 1)))
                b = B_BEDROCK;
            else
            {
                r = rand() & 255;
                b = B_STONE;
                if (y >= 25 && r < 5)
                    b = B_DIAMOND_ORE;
                else if (y >= 17 && r < 16)
                    b = B_IRON_ORE;
                else if (r < 30)
                    b = B_COAL_ORE;
            }
            world[(y << 6) + x] = b;
        }
    }
    /* caves: random worms */
    for (i = 0; i < 4; i++)
    {
        cx = 4 + (rand() % 56);
        cy = (i == 0) ? surface[cx] : 16 + (rand() % 10);
        for (r = 0; r < 46; r++)
        {
            carve(cx, cy);
            carve(cx + 1, cy);
            carve(cx, cy + 1);
            carve(cx + 1, cy + 1);
            switch (rand() & 3)
            {
            case 0: cx++; break;
            case 1: cx--; break;
            case 2: cy++; break;
            default: if (i != 0) cy--; else cx++; break;
            }
            if (cy > 27) cy = 27;
            if (cy < 3) cy = 3;
        }
    }
    /* beach: lowest surface spot becomes sand */
    best = 0;
    bestx = 20;
    for (x = 16; x < 56; x++)
        if (surface[x] > best)
        {
            best = surface[x];
            bestx = x;
        }
    for (x = bestx - 3; x <= bestx + 3; x++)
        for (y = surface[x]; y <= surface[x] + 2; y++)
            if (world[(y << 6) + x] == B_GRASS || world[(y << 6) + x] == B_DIRT)
                world[(y << 6) + x] = B_SAND;
    /* trees */
    x = 6 + (rand() % 3);
    while (x < WORLD_W - 3)
    {
        u16 top;
        h = surface[x];
        if (world[(h << 6) + x] == B_GRASS && h > 6)
        {
            top = h - 4 - (rand() & 1);
            for (y = top; y < h; y++)
                world[(y << 6) + x] = B_LOG;
            for (cy = top - 2; cy <= (s16)top; cy++)
                for (cx = x - 2; cx <= (s16)x + 2; cx++)
                {
                    if (cy == top - 2 && (cx == x - 2 || cx == x + 2))
                        continue;
                    if (world[(cy << 6) + cx] == B_AIR)
                        world[(cy << 6) + cx] = B_LEAVES;
                }
            world[((top - 3) << 6) + x] = B_LEAVES;
        }
        x += 7 + (rand() % 5);
    }
    /* grass tufts + flowers */
    for (x = 1; x < WORLD_W - 1; x++)
    {
        h = surface[x];
        if (world[(h << 6) + x] == B_GRASS && world[((h - 1) << 6) + x] == B_AIR)
        {
            r = rand() & 7;
            if (r < 2)
                world[((h - 1) << 6) + x] = B_TUFT;
            else if (r == 2)
                world[((h - 1) << 6) + x] = B_FLOWER;
        }
    }
    spawn_x = 4 * 16;
    spawn_y = (surface[4] - 2) * 16;
    world[((surface[4] - 1) << 6) + 4] = B_AIR;
    world[((surface[4] - 2) << 6) + 4] = B_AIR;
}

void build_bg1(void)
{
    u16 x, y;
    for (y = 0; y < WORLD_H; y++)
        for (x = 0; x < WORLD_W; x++)
            bg1map[map_index(x, y)] = block_tile[world[(y << 6) + x]];
}

/* ---------------------------------------------------------------------- inventory */
void add_item(u8 it, u8 n)
{
    u8 i, free_slot = 255;
    if (it == I_NONE)
        return;
    if (inv[it] > 99 - n)
        inv[it] = 99;
    else
        inv[it] += n;
    for (i = 0; i < 9; i++)
    {
        if (hotbar[i] == it)
            return;
        if (hotbar[i] == I_NONE && free_slot == 255)
            free_slot = i;
    }
    if (free_slot != 255)
        hotbar[free_slot] = it;
}

void take_item(u8 it, u8 n)
{
    u8 i;
    inv[it] -= n;
    if (inv[it] == 0)
        for (i = 0; i < 9; i++)
            if (hotbar[i] == it)
                hotbar[i] = I_NONE;
}

u8 tool_tier(void)
{
    if (inv[I_DPICK]) return 4;
    if (inv[I_IPICK]) return 3;
    if (inv[I_SPICK]) return 2;
    if (inv[I_WPICK]) return 1;
    return 0;
}

char *tier_name(u8 t)
{
    switch (t)
    {
    case 1: return "WOOD";
    case 2: return "STONE";
    case 3: return "IRON";
    case 4: return "DIAMOND";
    }
    return "HAND";
}

u8 near_block(u8 b)
{
    s16 cx = (px + 8) >> 4, cy = (py + 16) >> 4, x, y;
    for (y = cy - 3; y <= cy + 3; y++)
        for (x = cx - 3; x <= cx + 3; x++)
            if (get_block(x, y) == b)
                return 1;
    return 0;
}

/* ---------------------------------------------------------------------- HUD */
void draw_hotbar(void)
{
    u8 i;
    hud_fill(0, 24, 32, 1, HUD_B_T | HUD_ATTR(7));
    hud_fill(0, 25, 32, 3, HUD_STRIP | HUD_ATTR(0));
    for (i = 0; i < 9; i++)
    {
        u16 c = 2 + i * 3;
        hud[(25 << 5) + c] = 0;
        hud[(25 << 5) + c + 1] = 0;
        hud[(26 << 5) + c] = 0;
        hud[(26 << 5) + c + 1] = 0;
        if (hotbar[i] != I_NONE && hotbar[i] < I_WPICK)
            hud_put(c, 27, num2(inv[hotbar[i]]), (i == sel) ? 1 : 0, 1);
    }
    hud_dirty = 1;
}

void draw_top_hud(void)
{
    u8 i;
    hud_fill(0, 1, 32, 2, HUD_STRIP | HUD_ATTR(0));
    hud_fill(0, 3, 32, 1, HUD_B_B | HUD_ATTR(7));
    for (i = 0; i < 10; i++)
        hud[(1 << 5) + 1 + i] = ((i < hp) ? HUD_HEART_FULL : HUD_HEART_EMPTY) | HUD_ATTR(2);
    hud_put(13, 1, "DAY", 0, 1);
    hud_put(17, 1, num2(day_count), 1, 1);
    switch (phase)
    {
    case 0: hud_put(20, 1, "SUNNY ", 1, 1); break;
    case 1: case 2: hud_put(20, 1, "DUSK  ", 1, 1); break;
    case 3: hud_put(20, 1, "NIGHT!", 4, 1); break;
    default: hud_put(20, 1, "DAWN  ", 1, 1); break;
    }
    hud_put(1, 2, "PICK:", 0, 1);
    hud_put(6, 2, tier_name(tool_tier()), 1, 1);
    if (hotbar[sel] != I_NONE)
        hud_put(15, 2, item_name[hotbar[sel]], 3, 1);
}

void draw_play_hud(void)
{
    hud_clear();
    draw_top_hud();
    draw_hotbar();
}

/* ---------------------------------------------------------------------- recipes */
u8 recipe_station_ok(u8 r)
{
    if (rc_st[r] == 1)
        return near_block(B_TABLE);
    if (rc_st[r] == 2)
        return near_block(B_FURNACE);
    return 1;
}

u8 recipe_ok(u8 r)
{
    if (inv[rc_a[r]] < rc_an[r])
        return 0;
    if (rc_b[r] && inv[rc_b[r]] < rc_bn[r])
        return 0;
    return recipe_station_ok(r);
}

void draw_craft(void)
{
    u8 r, row, n;
    hud_clear();
    hud_panel(1, 1, 30, 23);
    hud_put(3, 2, "CRAFTING", 1, 1);
    hud_put(14, 2, "TABLE:", 0, 1);
    hud_put(20, 2, near_block(B_TABLE) ? "Y" : "N", near_block(B_TABLE) ? 3 : 4, 1);
    hud_put(22, 2, "FURNACE:", 0, 1);
    hud_put(30, 2, near_block(B_FURNACE) ? "Y" : "N", near_block(B_FURNACE) ? 3 : 4, 1);
    for (r = 0; r < NUM_RECIPES; r++)
    {
        row = 4 + r;
        hud_put(3, row, (r == craft_cur) ? ">" : " ", 1, 1);
        hud_put(5, row, num(rc_outn[r]), (r == craft_cur) ? 1 : 0, 1);
        hud_put(7, row, item_name[rc_out[r]], (r == craft_cur) ? 1 : 0, 1);
        if (recipe_ok(r))
            hud_put(25, row, "READY", 3, 1);
        else if (!recipe_station_ok(r))
            hud_put(25, row, rc_st[r] == 1 ? "TABLE" : "FURN.", 4, 1);
        else
            hud_put(25, row, " NEED", 4, 1);
    }
    r = craft_cur;
    hud_put(3, 17, "USES:", 0, 1);
    hud_put(9, 17, num(rc_an[r]), 1, 1);
    hud_put(11, 17, item_name[rc_a[r]], 1, 1);
    if (rc_b[r])
    {
        hud_put(9, 18, num(rc_bn[r]), 1, 1);
        hud_put(11, 18, item_name[rc_b[r]], 1, 1);
    }
    hud_put(3, 19, "HAVE:", 0, 1);
    hud_put(9, 19, num(inv[rc_a[r]]), inv[rc_a[r]] >= rc_an[r] ? 3 : 4, 1);
    if (rc_b[r])
        hud_put(9, 20, num(inv[rc_b[r]]), inv[rc_b[r]] >= rc_bn[r] ? 3 : 4, 1);
    hud_put(3, 22, "A:CRAFT  X/B:CLOSE  UP/DN", 0, 1);
    n = 0;
    draw_hotbar();
}

void do_craft(void)
{
    u8 r = craft_cur;
    if (!recipe_ok(r))
    {
        sfx(SFX_HURT);
        return;
    }
    take_item(rc_a[r], rc_an[r]);
    if (rc_b[r])
        take_item(rc_b[r], rc_bn[r]);
    add_item(rc_out[r], rc_outn[r]);
    sfx(SFX_CRAFT);
    draw_craft();
}

/* ---------------------------------------------------------------------- palettes / video */
void load_phase_palette(void)
{
    u8 *p = (u8 *)&pal_day;
    switch (phase)
    {
    case 1: p = (u8 *)&pal_dusk1; break;
    case 2: p = (u8 *)&pal_dusk2; break;
    case 3: p = (u8 *)&pal_night; break;
    case 4: p = (u8 *)&pal_dawn1; break;
    case 5: p = (u8 *)&pal_dawn2; break;
    }
    dmaCopyCGram(p, 0, 256);
}

u8 compute_phase(void)
{
    if (day_tick < 3600) return 0;
    if (day_tick < 4000) return 1;
    if (day_tick < 4400) return 2;
    if (day_tick < 6600) return 3;
    if (day_tick < 6900) return 4;
    return 5;
}

void vblank_work(void)
{
    u8 i;
    if (pal_dirty)
    {
        load_phase_palette();
        pal_dirty = 0;
    }
    if (hud_dirty)
    {
        dmaCopyVram((u8 *)hud, VRAM_BG3_MAP, 2048);
        hud_dirty = 0;
    }
    REG_VMAIN = 0x80;
    for (i = 0; i < vq_len; i++)
    {
        REG_VMADDLH = vq_addr[i];
        REG_VMDATALH = vq_val[i];
    }
    vq_len = 0;
    bgSetScroll(0, cam_x, cam_y);
    bgSetScroll(1, cam_x >> 1, (cam_y >> 1) + 24);
}

void upload_world(void)
{
    setScreenOff();
    dmaCopyVram((u8 *)bg1map, VRAM_BG1_MAP, 4096);
    setScreenOn();
}

/* ---------------------------------------------------------------------- player */
void hurt_player(u8 dmg)
{
    if (hurt_cd || state != ST_PLAY)
        return;
    hp = (hp > dmg) ? hp - dmg : 0;
    hurt_cd = 50;
    regen_tick = 0;
    sfx(SFX_HURT);
    draw_top_hud();
    if (hp == 0)
    {
        state = ST_DEAD;
        hud_panel(6, 9, 20, 7);
        hud_put(10, 11, "YOU DIED!", 4, 1);
        hud_put(8, 13, "START: RESPAWN", 0, 1);
    }
}

void move_player(s16 dx)
{
    s16 nx = px + dx;
    s16 edge = (dx > 0) ? nx + 12 : nx + 3;
    if (nx < 0 || nx > WORLD_PX_W - 16)
        return;
    if (solid_px(edge, py + 2) || solid_px(edge, py + 16) || solid_px(edge, py + 30))
        return;
    px = nx;
}

void update_physics(void)
{
    s16 ny, step;
    if (vy < 96)
        vy += 4;
    py16 += vy;
    step = py16 >> 4;
    py16 -= step << 4;
    if (step > 0)
    {
        while (step--)
        {
            ny = py + 1;
            if (solid_px(px + 3, ny + 31) || solid_px(px + 12, ny + 31))
            {
                if (!on_ground)
                {
                    s16 fallen = (py - fall_start) >> 4;
                    if (fallen > 3)
                        hurt_player(fallen - 3);
                }
                on_ground = 1;
                vy = 0;
                py16 = 0;
                break;
            }
            py = ny;
            if (on_ground)
            {
                on_ground = 0;
                fall_start = py;
            }
        }
    }
    else if (step < 0)
    {
        on_ground = 0;
        while (step++)
        {
            ny = py - 1;
            if (ny < 0 || solid_px(px + 3, ny + 1) || solid_px(px + 12, ny + 1))
            {
                vy = 0;
                py16 = 0;
                break;
            }
            py = ny;
        }
        fall_start = py;
    }
    else if (!solid_px(px + 3, py + 32) && !solid_px(px + 12, py + 32))
    {
        if (on_ground)
            fall_start = py;
        on_ground = 0;
    }
}

void target_tile(s16 *tx, s16 *ty)
{
    s16 cx = (px + 8) >> 4;
    s16 fy = (py + 31) >> 4;
    s16 dx = aim_dx[aim];
    if (facing)
        dx = -dx;
    *tx = cx + dx;
    *ty = fy + aim_dy[aim];
}

u8 mob_in_reach(void)
{
    u8 i;
    s16 dx, dy;
    for (i = 0; i < MAX_MOBS; i++)
    {
        if (mob_type[i] == MOB_NONE)
            continue;
        dx = mob_x[i] - px;
        dy = mob_y[i] - py;
        if (dy < -24 || dy > 28)
            continue;
        if (!facing && dx >= -4 && dx <= 28)
            return i;
        if (facing && dx <= 4 && dx >= -28)
            return i;
    }
    return 255;
}

void attack_mob(u8 i)
{
    u8 dmg = inv[I_SWORD] ? 3 : 1;
    sfx(SFX_HURT);
    mob_x[i] += facing ? -10 : 10;
    mob_vy[i] = -24;
    if (mob_hp[i] <= dmg)
    {
        mob_type[i] = MOB_NONE;
        if (rand() & 1)
            add_item(I_COAL, 1);
        message("MOB DEFEATED!", 3);
        draw_hotbar();
    }
    else
        mob_hp[i] -= dmg;
}

void do_mine(void)
{
    s16 tx, ty;
    u8 b, need_tier, t;
    u16 need;
    target_tile(&tx, &ty);
    if (tx < 0 || tx >= WORLD_W || ty < 0 || ty >= WORLD_H)
        return;
    if (tx != mine_x || ty != mine_y)
    {
        mine_x = tx;
        mine_y = ty;
        mine_prog = 0;
    }
    b = world[(ty << 6) + tx];
    if (block_hard[b] == 0)
    {
        mine_prog = 0;
        return;
    }
    need_tier = block_tier[b];
    t = tool_tier();
    if (need_tier > t)
    {
        if (msg_timer == 0)
        {
            if (need_tier == 9)
                message("UNBREAKABLE!", 4);
            else if (need_tier == 1)
                message("NEED A WOOD PICK", 4);
            else if (need_tier == 2)
                message("NEED A STONE PICK", 4);
            else
                message("NEED AN IRON PICK", 4);
        }
        mine_prog = 0;
        return;
    }
    need = block_hard[b] << 2;
    if (mine_prog == 0)
        sfx(SFX_DIG);
    mine_prog += tool_speed[t];
    if (mine_prog >= need)
    {
        u8 drop = block_drop[b];
        mine_prog = 0;
        set_block(tx, ty, empty_for(tx, ty));
        if (b == B_LEAVES)
            drop = ((rand() & 7) == 0) ? I_APPLE : I_NONE;
        if (b == B_TORCH || b == B_FLOWER || b == B_TUFT)
            drop = (b == B_TORCH) ? I_TORCH : I_NONE;
        if (drop != I_NONE)
            add_item(drop, 1);
        sfx(SFX_BREAK);
        if (ty > 0)
            settle_sand(tx, ty - 1);
        draw_top_hud();
        draw_hotbar();
    }
}

void do_use(void)
{
    s16 tx, ty, pl, pr;
    u8 it = hotbar[sel], b, cur;
    if (it == I_APPLE)
    {
        if (hp < 10)
        {
            hp = (hp + 3 > 10) ? 10 : hp + 3;
            take_item(I_APPLE, 1);
            sfx(SFX_CRAFT);
            message("YUM! +3 HEALTH", 3);
            draw_top_hud();
            draw_hotbar();
        }
        return;
    }
    b = item_places[it];
    if (it == I_NONE || b == 0 || inv[it] == 0)
        return;
    target_tile(&tx, &ty);
    if (tx < 0 || tx >= WORLD_W || ty < 0 || ty >= WORLD_H)
        return;
    cur = world[(ty << 6) + tx];
    if (cur != B_AIR && cur != B_CAVE && cur != B_TUFT && cur != B_FLOWER)
        return;
    pl = (px + 3) >> 4;
    pr = (px + 12) >> 4;
    if (block_solid[b] && (tx == pl || tx == pr) && ty >= (py >> 4) && ty <= ((py + 31) >> 4))
        return;
    set_block(tx, ty, b);
    take_item(it, 1);
    sfx(SFX_PLACE);
    if (b == B_SAND)
        settle_sand(tx, ty);
    draw_top_hud();
    draw_hotbar();
}

/* ---------------------------------------------------------------------- mobs */
void spawn_mob(u8 type, s16 tx)
{
    u8 i;
    s16 y;
    if (tx < 1 || tx >= WORLD_W - 1)
        return;
    for (i = 0; i < MAX_MOBS; i++)
    {
        if (mob_type[i] != MOB_NONE)
            continue;
        y = 0;
        while (y < WORLD_H - 1 && !block_solid[world[(y << 6) + tx]])
            y++;
        mob_type[i] = type;
        mob_x[i] = tx << 4;
        mob_y[i] = (y << 4) - (type == MOB_ZOMBIE ? 32 : 16);
        mob_vy[i] = 0;
        mob_hp[i] = (type == MOB_ZOMBIE) ? 6 : 3;
        mob_dir[i] = 0;
        mob_cd[i] = 30;
        mob_ground[i] = 0;
        return;
    }
}

void update_mobs(void)
{
    u8 i, h;
    s16 dx, ny, edge;
    for (i = 0; i < MAX_MOBS; i++)
    {
        if (mob_type[i] == MOB_NONE)
            continue;
        h = (mob_type[i] == MOB_ZOMBIE) ? 32 : 16;
        if (mob_type[i] == MOB_ZOMBIE && phase == 0)
        {
            mob_type[i] = MOB_NONE; /* burns at sunrise */
            continue;
        }
        dx = px - mob_x[i];
        mob_dir[i] = (dx < 0) ? 1 : 0;
        if (mob_cd[i])
            mob_cd[i]--;
        /* horizontal */
        if ((mob_type[i] == MOB_ZOMBIE && (frame & 1)) || (mob_type[i] == MOB_SLIME && !mob_ground[i]))
        {
            if (dx > 8 || dx < -8)
            {
                s16 step = mob_dir[i] ? -1 : 1;
                edge = mob_dir[i] ? mob_x[i] - 1 + 2 : mob_x[i] + 1 + 13;
                if (!solid_px(edge, mob_y[i] + 2) && !solid_px(edge, mob_y[i] + h - 2))
                    mob_x[i] += step;
                else if (mob_ground[i] && mob_type[i] == MOB_ZOMBIE)
                    mob_vy[i] = -56;
            }
        }
        if (mob_type[i] == MOB_SLIME && mob_ground[i] && mob_cd[i] == 0)
        {
            mob_vy[i] = -48;
            mob_cd[i] = 70;
        }
        /* vertical */
        if (mob_vy[i] < 80)
            mob_vy[i] += 4;
        ny = mob_y[i] + (mob_vy[i] >> 4);
        if (mob_vy[i] > 0 && (solid_px(mob_x[i] + 3, ny + h) || solid_px(mob_x[i] + 12, ny + h)))
        {
            mob_y[i] = ((ny + h) & ~15) - h;
            mob_vy[i] = 0;
            mob_ground[i] = 1;
        }
        else if (mob_vy[i] < 0 && (solid_px(mob_x[i] + 3, ny) || solid_px(mob_x[i] + 12, ny)))
        {
            mob_vy[i] = 0;
        }
        else
        {
            mob_y[i] = ny;
            mob_ground[i] = (mob_vy[i] == 0 && (solid_px(mob_x[i] + 3, mob_y[i] + h) || solid_px(mob_x[i] + 12, mob_y[i] + h)));
        }
        if (mob_y[i] > WORLD_PX_H)
        {
            mob_type[i] = MOB_NONE;
            continue;
        }
        /* contact damage */
        if (dx > -12 && dx < 12 && (py + 30) > mob_y[i] && py < mob_y[i] + h - 2)
        {
            hurt_player(mob_type[i] == MOB_ZOMBIE ? 2 : 1);
            move_player(dx > 0 ? 6 : -6);
        }
    }
    /* night spawns */
    spawn_timer++;
    if (phase == 3 && spawn_timer > 240)
    {
        spawn_timer = 0;
        spawn_mob(MOB_ZOMBIE, ((px >> 4) + ((rand() & 1) ? 11 : -11)));
    }
    else if (phase == 0 && spawn_timer > 1500)
    {
        spawn_timer = 0;
        spawn_mob(MOB_SLIME, ((px >> 4) + ((rand() & 1) ? 10 : -10)));
    }
}

/* ---------------------------------------------------------------------- sprites */
void put_spr(u16 id, s16 x, s16 y, u8 prio, u8 hflip, u16 gfx, u8 pal)
{
    if (x < -16 || x > 256 || y < -16 || y > 224)
    {
        oamSetVisible(id, OBJ_HIDE);
        return;
    }
    oamSet(id, x & 0x1FF, y & 0xFF, prio, hflip, 0, gfx, pal);
    oamSetEx(id, OBJ_SMALL, OBJ_SHOW);
}

void draw_sprites(void)
{
    u8 i;
    s16 sx, sy, tx, ty;
    u16 legs, head;
    /* hotbar */
    if (state == ST_TITLE)
    {
        for (i = 0; i < 20; i++)
            oamSetVisible(i << 2, OBJ_HIDE);
    }
    else
    {
        put_spr(0, 16 + sel * 24, 200, 3, 0, CELL_SELECT, 2);
        for (i = 0; i < 9; i++)
        {
            u8 it = hotbar[i];
            if (it == I_NONE)
                put_spr(4 + (i << 2), 16 + i * 24, 200, 3, 0, CELL_EMPTY, 2);
            else
                put_spr(4 + (i << 2), 16 + i * 24, 200, 3, 0, item_cell[it], item_pal[it]);
        }
    }
    if (state == ST_TITLE || state == ST_CRAFT || state == ST_PAUSE)
    {
        for (i = 10; i < 20; i++)
            oamSetVisible(i << 2, OBJ_HIDE);
        return;
    }
    /* reticle + crack */
    target_tile(&tx, &ty);
    put_spr(40, (tx << 4) - cam_x, (ty << 4) - cam_y, 2, 0, CELL_RETICLE, 2);
    if (mine_prog && tx == mine_x && ty == mine_y)
    {
        u16 need = block_hard[world[(ty << 6) + tx]] << 2;
        u8 stage = need ? (mine_prog << 2) / need : 0;
        if (stage > 3)
            stage = 3;
        put_spr(44, (tx << 4) - cam_x, (ty << 4) - cam_y, 2, 0, crack_cell[stage], 2);
    }
    else
        oamSetVisible(44, OBJ_HIDE);
    /* player (blink while hurt) */
    sx = px - cam_x;
    sy = py - cam_y;
    if (hurt_cd && (hurt_cd & 4))
    {
        oamSetVisible(48, OBJ_HIDE);
        oamSetVisible(52, OBJ_HIDE);
    }
    else
    {
        head = mine_anim ? CELL_P_MINE : CELL_P_HEAD;
        legs = CELL_P_LEGS0;
        if (!on_ground)
            legs = CELL_P_LEGS1;
        else if (walk_anim)
            legs = (walk_anim & 8) ? CELL_P_LEGS1 : CELL_P_LEGS2;
        put_spr(48, sx, sy, 2, facing, head, 0);
        put_spr(52, sx, sy + 16, 2, facing, legs, 0);
    }
    /* mobs */
    for (i = 0; i < MAX_MOBS; i++)
    {
        u16 id = 56 + (i << 3);
        if (mob_type[i] == MOB_NONE)
        {
            oamSetVisible(id, OBJ_HIDE);
            oamSetVisible(id + 4, OBJ_HIDE);
            continue;
        }
        sx = mob_x[i] - cam_x;
        sy = mob_y[i] - cam_y;
        if (mob_type[i] == MOB_ZOMBIE)
        {
            put_spr(id, sx, sy, 2, mob_dir[i], CELL_Z_HEAD, 1);
            put_spr(id + 4, sx, sy + 16, 2, mob_dir[i], (frame & 16) ? CELL_Z_LEGS1 : CELL_Z_LEGS2, 1);
        }
        else
        {
            put_spr(id, sx, sy, 2, mob_dir[i], mob_ground[i] ? CELL_SLIME2 : CELL_SLIME1, 1);
            oamSetVisible(id + 4, OBJ_HIDE);
        }
    }
}

void update_camera(void)
{
    cam_x = px + 8 - 128;
    cam_y = py + 16 - 104;
    if (cam_x < 0) cam_x = 0;
    if (cam_x > WORLD_PX_W - 256) cam_x = WORLD_PX_W - 256;
    if (cam_y < 0) cam_y = 0;
    if (cam_y > WORLD_PX_H - 224) cam_y = WORLD_PX_H - 224;
}

/* ---------------------------------------------------------------------- save / load */
void save_world(void)
{
    save_hdr[0] = 'B'; save_hdr[1] = 'C'; save_hdr[2] = '9'; save_hdr[3] = '3';
    save_hdr[4] = px & 255; save_hdr[5] = px >> 8;
    save_hdr[6] = py & 255; save_hdr[7] = py >> 8;
    save_hdr[8] = hp;
    save_hdr[9] = day_tick & 255; save_hdr[10] = day_tick >> 8;
    save_hdr[11] = day_count;
    save_hdr[12] = sel;
    save_hdr[13] = spawn_x & 255; save_hdr[14] = spawn_x >> 8;
    save_hdr[15] = spawn_y & 255; save_hdr[16] = spawn_y >> 8;
    consoleCopySramWithOffset(save_hdr, 32, 0);
    consoleCopySramWithOffset(inv, NUM_ITEMS, 32);
    consoleCopySramWithOffset(hotbar, 9, 64);
    consoleCopySramWithOffset(surface, WORLD_W, 80);
    consoleCopySramWithOffset(world, WORLD_W * WORLD_H, 160);
    sfx(SFX_CRAFT);
    message("WORLD SAVED TO SRAM", 3);
}

u8 save_valid(void)
{
    consoleLoadSramWithOffset(save_hdr, 32, 0);
    return save_hdr[0] == 'B' && save_hdr[1] == 'C' && save_hdr[2] == '9' && save_hdr[3] == '3';
}

void load_world(void)
{
    consoleLoadSramWithOffset(save_hdr, 32, 0);
    consoleLoadSramWithOffset(inv, NUM_ITEMS, 32);
    consoleLoadSramWithOffset(hotbar, 9, 64);
    consoleLoadSramWithOffset(surface, WORLD_W, 80);
    consoleLoadSramWithOffset(world, WORLD_W * WORLD_H, 160);
    px = save_hdr[4] | (save_hdr[5] << 8);
    py = save_hdr[6] | (save_hdr[7] << 8);
    hp = save_hdr[8];
    day_tick = save_hdr[9] | (save_hdr[10] << 8);
    day_count = save_hdr[11];
    sel = save_hdr[12];
    spawn_x = save_hdr[13] | (save_hdr[14] << 8);
    spawn_y = save_hdr[15] | (save_hdr[16] << 8);
}

/* ---------------------------------------------------------------------- game flow */
void reset_player(void)
{
    px = spawn_x;
    py = spawn_y;
    px16 = py16 = 0;
    vy = 0;
    on_ground = 0;
    facing = 0;
    aim = 3;
    hp = 10;
    hurt_cd = 0;
    fall_start = py;
}

void start_game(u8 from_save)
{
    u8 i;
    for (i = 0; i < MAX_MOBS; i++)
        mob_type[i] = MOB_NONE;
    if (from_save)
    {
        load_world();
        on_ground = 0;
        vy = 0;
        aim = 3;
        hurt_cd = 0;
        fall_start = py;
    }
    else
    {
        for (i = 0; i < NUM_ITEMS; i++)
            inv[i] = 0;
        for (i = 0; i < 9; i++)
            hotbar[i] = I_NONE;
        sel = 0;
        seed = frame ^ 0x5A93;
        generate_world(seed);
        reset_player();
        day_tick = 0;
        day_count = 1;
        add_item(I_TORCH, 2);
    }
    build_bg1();
    upload_world();
    phase = compute_phase();
    last_phase = phase;
    pal_dirty = 1;
    mine_prog = 0;
    spawn_timer = 0;
    state = ST_PLAY;
    update_camera();
    draw_play_hud();
    message(from_save ? "WORLD LOADED" : "MINE WOOD: HOLD Y AT A TREE", 1);
    if (!from_save)
        spawn_mob(MOB_SLIME, 22);
}

/* 5x7 block-letter logo using rows encoded as bitmasks (bit4 = leftmost) */
const u8 logo_B[7] = {0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E};
const u8 logo_L[7] = {0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F};
const u8 logo_O[7] = {0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E};
const u8 logo_C[7] = {0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E};
const u8 logo_K[7] = {0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11};
const u8 logo_R[7] = {0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11};
const u8 logo_A[7] = {0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11};
const u8 logo_F[7] = {0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10};
const u8 logo_T[7] = {0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04};

void logo_letter(const u8 *g, u16 col, u16 row, u8 stone)
{
    u16 r, c;
    for (r = 0; r < 7; r++)
        for (c = 0; c < 5; c++)
            if (g[r] & (0x10 >> c))
            {
                u16 t;
                if (stone)
                    t = HUD_LOGO_STONE | HUD_ATTR(6);
                else
                    t = ((r == 0 || !(g[r - 1] & (0x10 >> c))) ? HUD_LOGO_TOP : HUD_LOGO_DIRT) | HUD_ATTR(5);
                hud[((row + r) << 5) + col + c] = t;
            }
}

void draw_title(u8 has_save)
{
    hud_clear();
    logo_letter(logo_B, 1, 2, 0);
    logo_letter(logo_L, 7, 2, 0);
    logo_letter(logo_O, 13, 2, 0);
    logo_letter(logo_C, 19, 2, 0);
    logo_letter(logo_K, 25, 2, 0);
    logo_letter(logo_C, 1, 10, 1);
    logo_letter(logo_R, 7, 10, 1);
    logo_letter(logo_A, 13, 10, 1);
    logo_letter(logo_F, 19, 10, 1);
    logo_letter(logo_T, 25, 10, 1);
    hud_panel(3, 18, 26, 8);
    hud_put(5, 19, "'93  16-BIT  EDITION", 1, 1);
    hud_put(5, 21, "START/A: NEW WORLD", 0, 1);
    hud_put(5, 22, has_save ? "X: CONTINUE SAVE" : "(NO SAVE IN SRAM)", has_save ? 3 : 4, 1);
    hud_put(5, 24, "DEMAKE EVERYTHING", 0, 1);
}

void pause_screen(void)
{
    hud_clear();
    hud_panel(2, 2, 28, 21);
    hud_put(12, 3, "PAUSED", 1, 1);
    hud_put(4, 5, "D-PAD  WALK / AIM", 0, 1);
    hud_put(4, 6, "B      JUMP", 0, 1);
    hud_put(4, 7, "Y      MINE / ATTACK", 0, 1);
    hud_put(4, 8, "A      PLACE / EAT", 0, 1);
    hud_put(4, 9, "L / R  HOTBAR SLOT", 0, 1);
    hud_put(4, 10, "X      CRAFTING", 0, 1);
    hud_put(4, 11, "SELECT SAVE (IN PLAY)", 0, 1);
    hud_put(4, 13, "PICK TIER:", 0, 1);
    hud_put(15, 13, tier_name(tool_tier()), 3, 1);
    hud_put(4, 14, "SEED:", 0, 1);
    hud_put(10, 14, num(seed), 1, 1);
    hud_put(4, 16, "TIP: TABLE+FURNACE UNLOCK", 0, 1);
    hud_put(4, 17, "IRON + DIAMOND PICKS.", 0, 1);
    hud_put(4, 19, "SELECT: REST TILL", 0, 1);
    hud_put(22, 19, phase == 0 ? "NIGHT" : "DAY", 1, 1);
    hud_put(4, 20, "START: RESUME", 3, 1);
    draw_hotbar();
}

/* ---------------------------------------------------------------------- main */
int main(void)
{
    u8 has_save, i;
    s16 title_dir = 1;

    spcBoot();
    spcSetBank(&SOUNDBANK__);
    spcStop();
    for (i = 0; i < NUM_SFX; i++)
        spcLoadEffect(i);
    snd_ok = 1;

    setScreenOff();
    dmaCopyCGram((u8 *)&pal_day, 0, 512);
    dmaCopyVram((u8 *)&hud_pic, VRAM_BG3_GFX, &hud_pic_end - &hud_pic);
    dmaCopyVram((u8 *)&blocks_pic, VRAM_BG1_GFX, &blocks_pic_end - &blocks_pic);
    dmaCopyVram((u8 *)&far_pic, VRAM_BG2_GFX, &far_pic_end - &far_pic);
    dmaCopyVram((u8 *)&far_map, VRAM_BG2_MAP, &far_map_end - &far_map);
    dmaCopyVram((u8 *)&sprites_pic, VRAM_OBJ_GFX, &sprites_pic_end - &sprites_pic);

    bgSetGfxPtr(0, VRAM_BG1_GFX);
    bgSetMapPtr(0, VRAM_BG1_MAP, SC_64x32);
    bgSetGfxPtr(1, VRAM_BG2_GFX);
    bgSetMapPtr(1, VRAM_BG2_MAP, SC_32x32);
    bgSetGfxPtr(2, VRAM_BG3_GFX);
    bgSetMapPtr(2, VRAM_BG3_MAP, SC_32x32);
    oamInitGfxAttr(VRAM_OBJ_GFX, OBJ_SIZE16_L32);
    oamClear(0, 0);
    setMode(BG_MODE1, BG3_MODE1_PRIORITY_HIGH | BG1_TSIZE16x16);

    /* attract-mode world behind the title */
    seed = 1993;
    generate_world(seed);
    build_bg1();
    dmaCopyVram((u8 *)bg1map, VRAM_BG1_MAP, 4096);
    has_save = save_valid();
    draw_title(has_save);
    dmaCopyVram((u8 *)hud, VRAM_BG3_MAP, 2048);
    hud_dirty = 0;
    cam_x = 0;
    cam_y = 40;
    state = ST_TITLE;
    phase = 0;
    setScreenOn();

    while (1)
    {
        frame++;
        pad = padsCurrent(0);
        pressed = pad & ~pad_prev;
        pad_prev = pad;

        if (state == ST_TITLE)
        {
            cam_x += title_dir;
            if ((frame & 127) == 0)
            {
                phase = (phase + 1) % 6;
                pal_dirty = 1;
            }
            if (cam_x >= WORLD_PX_W - 256 || cam_x <= 0)
                title_dir = -title_dir;
            if ((frame & 31) == 0)
                hud_put(5, 21, (frame & 32) ? "START/A: NEW WORLD" : "                  ", 0, 1);
            if (pressed & (KEY_START | KEY_A))
                start_game(0);
            else if ((pressed & KEY_X) && has_save)
                start_game(1);
        }
        else if (state == ST_PLAY)
        {
            /* menus */
            if (pressed & KEY_START)
            {
                state = ST_PAUSE;
                pause_screen();
            }
            else if (pressed & KEY_X)
            {
                state = ST_CRAFT;
                draw_craft();
            }
            else
            {
                if (pressed & KEY_SELECT)
                    save_world();
                if (pressed & KEY_R)
                {
                    sel = (sel + 1) % 9;
                    draw_top_hud();
                    draw_hotbar();
                }
                if (pressed & KEY_L)
                {
                    sel = (sel + 8) % 9;
                    draw_top_hud();
                    draw_hotbar();
                }
                if ((pressed & KEY_UP) && aim > 0)
                    aim--;
                if ((pressed & KEY_DOWN) && aim < 5)
                    aim++;
                if (pad & KEY_LEFT)
                {
                    facing = 1;
                    move_player(-1);
                    if (frame & 1)
                        move_player(-1);
                    walk_anim++;
                }
                else if (pad & KEY_RIGHT)
                {
                    facing = 0;
                    move_player(1);
                    if (frame & 1)
                        move_player(1);
                    walk_anim++;
                }
                else
                    walk_anim = 0;
                if ((pressed & KEY_B) && on_ground)
                {
                    vy = -62;
                    on_ground = 0;
                    fall_start = py;
                    sfx(SFX_JUMP);
                }
                update_physics();
                if (pad & KEY_Y)
                {
                    u8 m = mob_in_reach();
                    mine_anim = (frame & 8) ? 1 : 0;
                    if (m != 255)
                    {
                        if (pressed & KEY_Y)
                            attack_mob(m);
                    }
                    else
                        do_mine();
                }
                else
                {
                    mine_anim = 0;
                    mine_prog = 0;
                }
                if (pressed & KEY_A)
                    do_use();
                update_mobs();
                if (hurt_cd)
                    hurt_cd--;
                regen_tick++;
                if (regen_tick > 600 && hp < 10 && state == ST_PLAY)
                {
                    regen_tick = 0;
                    hp++;
                    draw_top_hud();
                }
                if (msg_timer)
                {
                    msg_timer--;
                    if (msg_timer == 0)
                        hud_fill(0, 5, 32, 1, 0);
                }
                day_tick++;
                if (day_tick >= DAY_LEN)
                {
                    day_tick = 0;
                    if (day_count < 99)
                        day_count++;
                }
                phase = compute_phase();
                if (phase != last_phase)
                {
                    last_phase = phase;
                    pal_dirty = 1;
                    draw_top_hud();
                    if (phase == 3)
                        message("NIGHT FALLS - ZOMBIES RISE!", 4);
                }
                update_camera();
            }
        }
        else if (state == ST_CRAFT)
        {
            if (pressed & (KEY_X | KEY_B | KEY_START))
            {
                state = ST_PLAY;
                draw_play_hud();
            }
            else if (pressed & KEY_UP)
            {
                craft_cur = craft_cur ? craft_cur - 1 : NUM_RECIPES - 1;
                draw_craft();
            }
            else if (pressed & KEY_DOWN)
            {
                craft_cur = (craft_cur + 1) % NUM_RECIPES;
                draw_craft();
            }
            else if (pressed & KEY_A)
                do_craft();
        }
        else if (state == ST_PAUSE)
        {
            if (pressed & KEY_START)
            {
                state = ST_PLAY;
                draw_play_hud();
            }
            else if (pressed & KEY_SELECT)
            {
                /* rest until the next nightfall / sunrise (a campfire wait, not a bed) */
                day_tick = (phase == 0) ? 4400 : 0;
                if (day_tick == 0 && day_count < 99)
                    day_count++;
                state = ST_PLAY;
                draw_play_hud();
                message("TIME PASSES...", 1);
            }
        }
        else if (state == ST_DEAD)
        {
            if (pressed & KEY_START)
            {
                for (i = 0; i < MAX_MOBS; i++)
                    mob_type[i] = MOB_NONE;
                reset_player();
                state = ST_PLAY;
                update_camera();
                draw_play_hud();
                message("RESPAWNED - INVENTORY KEPT", 1);
            }
        }

        draw_sprites();
        if (snd_ok)
            spcProcess();
        WaitForVBlank();
        vblank_work();
    }
    return 0;
}
