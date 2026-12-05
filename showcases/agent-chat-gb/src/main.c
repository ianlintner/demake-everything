#include <gb/gb.h>
#include <gbdk/console.h>
#include <stdint.h>
#include <stdio.h>

/*
 * AGENT CHAT '89 — Nintendo Game Boy (DMG-01) Demake
 * Modern source: Example-React-AI-Chat-App (2026 agentic chat stack)
 * Framework: Demake Everything (dmk)
 */

enum Screen {
    SCR_TITLE = 0,
    SCR_MENU = 1,
    SCR_PLAN = 2,
    SCR_APPROVE = 3,
    SCR_RESULT = 4,
    SCR_STATS = 5
};

enum Tier {
    TIER_AUTO = 0,
    TIER_FAST = 1,
    TIER_DEEP = 2,
    TIER_RSCH = 3
};

typedef struct {
    const char *label;
    uint8_t auto_tier;
    uint8_t conf_pct;
    const char *skill;
    const char *step1;
    const char *step2;
    const char *step3;
    uint8_t needs_approval;
    const char *tool_name;
    const char *tool_risk;
    const char *payload1;
    const char *payload2;
    const char *ans1;
    const char *ans2;
    const char *ans3;
    const char *ans4;
    const char *cite_src;
    const char *cite_note;
    uint8_t est_tokens;
} PromptCase;

static const PromptCase CASES[4] = {
    {
        "PLAN GROW OPS",
        TIER_DEEP, 92, "PLANNER",
        "1.READ CONTEXT",
        "2.DRAFT STEPS",
        "3.WRITE SRAM",
        1,
        "WRITE_SRAM",
        "MEDIUM",
        "SAVE GOAL TO CART",
        "BANK 0 (32 BYTES)",
        "PLAN SAVED TO SRAM!",
        "3 STEPS VERIFIED.",
        "VPD TARGET: 1.0 KPA",
        "WATER CYCLE: 48 HR",
        "SRC: GROW-OPS/PLAN",
        "LOCAL CART CHECK OK",
        48
    },
    {
        "AUDIT OAUTH2",
        TIER_DEEP, 89, "SECURITY",
        "1.SCAN TOKENS",
        "2.CHECK PKCE",
        "3.PATCH RULE",
        1,
        "PATCH_AUTH",
        "HIGH",
        "ENFORCE PKCE S256",
        "LOCAL POLICY ONLY",
        "OAUTH2 AUDIT CLEAN!",
        "PKCE S256 ENFORCED.",
        "0 SECRET LEAKS IN",
        "LOCAL 8KB WRAM!",
        "SRC: ADR-0004 SEC",
        "FAIL-CLOSED GATE OK",
        64
    },
    {
        "RESEARCH 6502",
        TIER_RSCH, 95, "RESEARCH",
        "1.QUERY INDEX",
        "2.VERIFY REFS",
        "3.SYNTH BRIEF",
        0,
        "NONE",
        "LOW",
        "READ-ONLY ROM",
        "NO SIDE EFFECTS",
        "DMG USES SM83 CORE,",
        "8080/Z80 HYBRID AT",
        "4.19 MHZ. 20X18",
        "TILES, 4 SHADES.",
        "SRC: DMG-01 MANUAL",
        "CITED FROM ROM DATA",
        52
    },
    {
        "PING CLOUD API",
        TIER_FAST, 99, "CUT-GATE",
        "1.CHECK NET",
        "2.ERA POLICY",
        "3.LOCAL FALLBK",
        0,
        "NONE",
        "NONE",
        "NO NIC ON DMG-01",
        "SUBSTITUTED LOCAL",
        "ERA CUT ALERT!",
        "NO HTTP/SSE ON DMG.",
        "SWITCHYARD DROPPED,",
        "LOCAL 8-BIT ACTIVE!",
        "SRC: CUTSHEET.MD",
        "NET: NONE ON 1989GB",
        24
    }
};

static const char *TIER_NAMES[4] = { "AUTO", "FAST", "DEEP", "RSCH" };

static uint8_t screen = SCR_TITLE;
static uint8_t prev_screen = SCR_MENU;
static uint8_t dark_theme = 1;
static uint8_t cursor = 0;
static uint8_t tier_override = TIER_AUTO;
static uint8_t active_tier = TIER_DEEP;
static uint8_t plan_step = 0;
static uint8_t plan_timer = 0;
static uint8_t denied_last = 0;
static uint8_t reveal_chars = 0;
static uint8_t reveal_tick = 0;

static uint16_t stat_runs = 0;
static uint16_t stat_approved = 0;
static uint16_t stat_denied = 0;
static uint16_t stat_tokens = 0;

static void apu_init(void) {
    NR52_REG = 0x80U;
    NR50_REG = 0x77U;
    NR51_REG = 0x11U;
}

static void sfx_tone(uint16_t freq, uint8_t env) {
    NR10_REG = 0x00U;
    NR11_REG = 0x80U;
    NR12_REG = env;
    NR13_REG = (uint8_t)(freq & 0xFFU);
    NR14_REG = (uint8_t)(0x80U | ((freq >> 8) & 0x07U));
}

static void sfx_boot(void) {
    sfx_tone(1546U, 0xD2U);
    vsync(); vsync(); vsync(); vsync();
    sfx_tone(1798U, 0xE3U);
}

static void sfx_tick(void) {
    sfx_tone(1450U, 0xA1U);
}

static void sfx_alert(void) {
    sfx_tone(1200U, 0xE2U);
    vsync(); vsync(); vsync();
    sfx_tone(1600U, 0xE2U);
}

static void sfx_ok(void) {
    sfx_tone(1400U, 0xE2U);
    vsync(); vsync(); vsync();
    sfx_tone(1750U, 0xE3U);
}

static void sfx_deny(void) {
    sfx_tone(750U, 0xE3U);
}

static void apply_theme(void) {
    /* High-contrast DMG palette: 0x03 Dark Graphite vs 0xFC Classic Light */
    BGP_REG = dark_theme ? 0x03U : 0xFCU;
}

static void begin_redraw(void) {
    vsync();
    DISPLAY_OFF;
    cls();
}

static void end_redraw(void) {
    SHOW_BKG;
    DISPLAY_ON;
}

static void draw_title(void) {
    begin_redraw();
    gotoxy(0, 0);  printf("+------------------+");
    gotoxy(0, 1);  printf("|  AGENT CHAT '89  |");
    gotoxy(0, 2);  printf("|  DMG-01 EDITION  |");
    gotoxy(0, 3);  printf("+------------------+");
    gotoxy(2, 5);  printf("[o_o]  4.19 MHZ");
    gotoxy(1, 6);  printf("/|===|\\ 8KB WRAM");
    gotoxy(2, 7);  printf("/   \\  NO NET!");
    gotoxy(0, 9);  printf(" 2026 REACT AGENTIC");
    gotoxy(0, 10); printf(" STACK -> 32KB CART");
    gotoxy(2, 12); printf("> PRESS START <");
    gotoxy(0, 14); printf("--------------------");
    gotoxy(0, 15); printf("SEL:DARK/LGT B:STATS");
    gotoxy(0, 16); printf("DEMAKE EVERYTHING V1");
    end_redraw();
}

static void draw_menu(void) {
    uint8_t i;
    begin_redraw();
    gotoxy(0, 0);
    printf("AGENT'89 [%s] %s", TIER_NAMES[tier_override], dark_theme ? "DRK" : "LGT");
    gotoxy(0, 1);  printf("====================");
    gotoxy(0, 2);  printf("SELECT PROMPT:");
    for (i = 0; i < 4; i++) {
        gotoxy(0, (uint8_t)(4 + i));
        printf("%c %s", (i == cursor) ? '>' : ' ', CASES[i].label);
    }
    gotoxy(0, 9);  printf("--------------------");
    gotoxy(0, 10); printf("TIER: %s (L/R)", TIER_NAMES[tier_override]);
    gotoxy(0, 11); printf("NET:  NONE (DROPPED)");
    gotoxy(0, 12); printf("DB:   SRAM (SUBST)");
    gotoxy(0, 14); printf("--------------------");
    gotoxy(0, 15); printf("A:RUN  U/D:PICK");
    gotoxy(0, 16); printf("L/R:TIER  SEL:THEME");
    gotoxy(0, 17); printf("B:CUT SHEET / STATS");
    end_redraw();
}

static void draw_plan(void) {
    const PromptCase *c = &CASES[cursor];
    const char *s1 = (plan_step >= 1) ? "[OK]" : "[..]";
    const char *s2 = (plan_step >= 2) ? "[OK]" : ((plan_step == 1) ? "[..]" : "[  ]");
    const char *s3 = (plan_step >= 3) ? "[OK]" : ((plan_step == 2) ? "[..]" : "[  ]");

    begin_redraw();
    gotoxy(0, 0);  printf("ROUTE DECISION");
    gotoxy(0, 1);  printf("====================");
    gotoxy(0, 2);  printf("TIER:%s CONF:%u%%", TIER_NAMES[active_tier], (unsigned)c->conf_pct);
    gotoxy(0, 3);  printf("SKILL: %s", c->skill);
    gotoxy(0, 4);  printf("--------------------");
    gotoxy(0, 5);  printf("GOAL PLAN (3 STEPS):");
    gotoxy(0, 7);  printf("%s", c->step1);
    gotoxy(16, 7); printf("%s", s1);
    gotoxy(0, 8);  printf("%s", c->step2);
    gotoxy(16, 8); printf("%s", s2);
    gotoxy(0, 9);  printf("%s", c->step3);
    gotoxy(16, 9); printf("%s", s3);
    gotoxy(0, 11); printf("PROGRESS:");
    gotoxy(0, 12);
    if (plan_step == 0)      printf("[####              ]");
    else if (plan_step == 1) printf("[##########        ]");
    else if (plan_step == 2) printf("[################  ]");
    else                     printf("[##################]");
    gotoxy(0, 14); printf("--------------------");
    gotoxy(0, 15); printf("ENGINE: LOCAL 8-BIT");
    gotoxy(0, 16); printf("B:CANCEL");
    end_redraw();
}

static void draw_approve(void) {
    const PromptCase *c = &CASES[cursor];
    begin_redraw();
    gotoxy(0, 0);  printf("! APPROVAL GATE !");
    gotoxy(0, 1);  printf("====================");
    gotoxy(0, 2);  printf("TOOL NEEDS CONSENT:");
    gotoxy(0, 4);  printf("TOOL: %s", c->tool_name);
    gotoxy(0, 5);  printf("RISK: %s", c->tool_risk);
    gotoxy(0, 7);  printf("PAYLOAD:");
    gotoxy(0, 8);  printf("%s", c->payload1);
    gotoxy(0, 9);  printf("%s", c->payload2);
    gotoxy(0, 11); printf("POLICY: FAIL-CLOSED");
    gotoxy(0, 12); printf("--------------------");
    gotoxy(0, 14); printf(" [A] APPROVE & RUN");
    gotoxy(0, 15); printf(" [B] DENY TOOL");
    gotoxy(0, 17); printf("SEL:THEME");
    end_redraw();
}

static void print_prefix(uint8_t y, const char *s, uint8_t budget) {
    uint8_t i = 0;
    gotoxy(0, y);
    while (s[i] != '\0' && i < budget) {
        putchar(s[i]);
        i++;
    }
}

static void draw_result_frame(void) {
    const PromptCase *c = &CASES[cursor];
    begin_redraw();
    gotoxy(0, 0);
    if (denied_last) {
        printf("AGENT REPLY [DENY]");
    } else {
        printf("AGENT REPLY [%s]", TIER_NAMES[active_tier]);
    }
    gotoxy(0, 1);  printf("====================");
    gotoxy(0, 9);  printf("--- CITATION [1] ---");
    if (denied_last) {
        gotoxy(0, 10); printf("SRC: SECURITY GATE");
        gotoxy(0, 11); printf("NO SIDE EFFECTS RUN");
    } else {
        gotoxy(0, 10); printf("%s", c->cite_src);
        gotoxy(0, 11); printf("%s", c->cite_note);
    }
    gotoxy(0, 13); printf("--------------------");
    gotoxy(0, 14); printf("TOK:%u", (unsigned)c->est_tokens);
    gotoxy(10, 14); printf("THEME:%s", dark_theme ? "DRK" : "LGT");
    gotoxy(0, 16); printf("A:MENU  B:STATS");
    gotoxy(0, 17); printf("SEL:THEME");
    end_redraw();
}

static void draw_result_body(void) {
    const PromptCase *c = &CASES[cursor];
    const char *l1 = denied_last ? "TOOL CALL DENIED!" : c->ans1;
    const char *l2 = denied_last ? "FAIL-CLOSED POLICY" : c->ans2;
    const char *l3 = denied_last ? "BLOCKED EXECUTION." : c->ans3;
    const char *l4 = denied_last ? "CART SRAM UNTOUCHED" : c->ans4;
    uint8_t rem = reveal_chars;

    print_prefix(3, l1, rem);
    if (rem > 20) { rem -= 20; print_prefix(4, l2, rem); }
    if (rem > 20) { rem -= 20; print_prefix(5, l3, rem); }
    if (rem > 20) { rem -= 20; print_prefix(6, l4, rem); }
}

static void draw_stats(void) {
    begin_redraw();
    gotoxy(0, 0);  printf("INSTRUMENT STATS");
    gotoxy(0, 1);  printf("====================");
    gotoxy(0, 2);  printf("RUNS:     %u", (unsigned)stat_runs);
    gotoxy(0, 3);  printf("APPROVED: %u", (unsigned)stat_approved);
    gotoxy(0, 4);  printf("DENIED:   %u", (unsigned)stat_denied);
    gotoxy(0, 5);  printf("TOKENS:   %u", (unsigned)stat_tokens);
    gotoxy(0, 7);  printf("--- ERA CUT SHEET --");
    gotoxy(0, 8);  printf("KEEP: ROUTE/PLAN/OK");
    gotoxy(0, 9);  printf("CMPR: 20X18 DMG HUD");
    gotoxy(0, 10); printf("SUBS: LOCAL 8B CORE");
    gotoxy(0, 11); printf("DROP: HTTP/PG/REDIS");
    gotoxy(0, 12); printf("DROP: OTEL/INNGEST");
    gotoxy(0, 14); printf("ROM: 32KB  DMG-01");
    gotoxy(0, 16); printf("A/B:BACK  SEL:THEME");
    end_redraw();
}

static void start_prompt_run(void) {
    const PromptCase *c = &CASES[cursor];
    active_tier = (tier_override == TIER_AUTO) ? c->auto_tier : tier_override;
    plan_step = 0;
    plan_timer = 0;
    denied_last = 0;
    screen = SCR_PLAN;
    sfx_tick();
    draw_plan();
}

static void enter_result(uint8_t denied) {
    const PromptCase *c = &CASES[cursor];
    denied_last = denied;
    stat_runs++;
    stat_tokens += c->est_tokens;
    reveal_chars = 0;
    reveal_tick = 0;
    screen = SCR_RESULT;
    draw_result_frame();
}

void main(void) {
    uint8_t prev_pad = 0;
    uint8_t cur_pad = 0;
    uint8_t pressed = 0;

    DISPLAY_ON;
    SHOW_BKG;
    apu_init();
    apply_theme();
    draw_title();
    sfx_boot();

    while (1) {
        vsync();
        cur_pad = joypad();
        pressed = (uint8_t)(cur_pad & (uint8_t)(~prev_pad));
        prev_pad = cur_pad;

        /* Global SELECT: Instrument Panel Dark/Light parity */
        if (pressed & J_SELECT) {
            dark_theme = (uint8_t)(!dark_theme);
            apply_theme();
            sfx_tick();
            if (screen == SCR_MENU) draw_menu();
            else if (screen == SCR_RESULT) { draw_result_frame(); draw_result_body(); }
        }

        if (screen == SCR_TITLE) {
            if (pressed & (J_START | J_A)) {
                sfx_ok();
                screen = SCR_MENU;
                draw_menu();
            } else if (pressed & J_B) {
                sfx_tick();
                prev_screen = SCR_TITLE;
                screen = SCR_STATS;
                draw_stats();
            }
        } else if (screen == SCR_MENU) {
            if (pressed & J_UP) {
                cursor = (cursor == 0) ? 3 : (uint8_t)(cursor - 1);
                sfx_tick();
                draw_menu();
            } else if (pressed & J_DOWN) {
                cursor = (uint8_t)((cursor + 1) & 3U);
                sfx_tick();
                draw_menu();
            } else if (pressed & J_LEFT) {
                tier_override = (tier_override == 0) ? 3 : (uint8_t)(tier_override - 1);
                sfx_tick();
                draw_menu();
            } else if (pressed & J_RIGHT) {
                tier_override = (uint8_t)((tier_override + 1) & 3U);
                sfx_tick();
                draw_menu();
            } else if (pressed & (J_A | J_START)) {
                start_prompt_run();
            } else if (pressed & J_B) {
                sfx_tick();
                prev_screen = SCR_MENU;
                screen = SCR_STATS;
                draw_stats();
            }
        } else if (screen == SCR_PLAN) {
            if (pressed & J_B) {
                sfx_deny();
                screen = SCR_MENU;
                draw_menu();
            } else {
                plan_timer++;
                if (plan_timer >= 14U) {
                    plan_timer = 0;
                    plan_step++;
                    if (plan_step == 2U && CASES[cursor].needs_approval) {
                        screen = SCR_APPROVE;
                        sfx_alert();
                        draw_approve();
                    } else if (plan_step >= 3U) {
                        sfx_ok();
                        enter_result(0);
                    } else {
                        sfx_tick();
                        draw_plan();
                    }
                }
            }
        } else if (screen == SCR_APPROVE) {
            if (pressed & J_A) {
                stat_approved++;
                sfx_ok();
                enter_result(0);
            } else if (pressed & J_B) {
                stat_denied++;
                sfx_deny();
                enter_result(1);
            }
        } else if (screen == SCR_RESULT) {
            if (reveal_chars < 80U) {
                reveal_tick++;
                if (reveal_tick >= 1U) {
                    reveal_tick = 0;
                    reveal_chars = (uint8_t)(reveal_chars + 4U);
                    if (reveal_chars > 80U) reveal_chars = 80U;
                    draw_result_body();
                    if ((reveal_chars & 12U) == 0U) {
                        sfx_tone(1620U, 0x61U);
                    }
                }
            }
            if (pressed & (J_A | J_START)) {
                if (reveal_chars < 80U) {
                    reveal_chars = 80U;
                    draw_result_body();
                } else {
                    sfx_tick();
                    screen = SCR_MENU;
                    draw_menu();
                }
            } else if (pressed & J_B) {
                sfx_tick();
                prev_screen = SCR_RESULT;
                screen = SCR_STATS;
                draw_stats();
            }
        } else if (screen == SCR_STATS) {
            if (pressed & (J_A | J_B | J_START)) {
                sfx_tick();
                screen = prev_screen;
                if (screen == SCR_TITLE) draw_title();
                else if (screen == SCR_MENU) draw_menu();
                else { draw_result_frame(); draw_result_body(); }
            }
        }
    }
}
