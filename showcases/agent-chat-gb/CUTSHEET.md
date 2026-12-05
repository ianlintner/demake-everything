# Demake Cut Sheet — Agent Chat '89 (DMG-01)

- **Modern Source:** `Agent Chat (Example-React-AI-Chat-App)` (`https://github.com/ianlintner/Example-React-AI-Chat-App`)
- **Retro Target:** Nintendo Game Boy (DMG-01) (1989 Handheld 8-bit)
- **Hardware Envelope:** Sharp LR35902 @ 4.19 MHz, 8 KB RAM, 160x144 (4 colors), max 32 KB ROM
- **Feature Triage:** 5 kept · 0 compressed · 4 substituted · 4 dropped

## Controls

- `START`: Enter Prompt Hub from Title Screen or launch selected prompt
- `UP/DOWN`: Move cursor across prompts in Prompt Hub
- `LEFT/RIGHT`: Cycle route tier override (AUTO / FAST / DEEP / RSCH)
- `A`: Run prompt, approve tool call at Approval Gate, or advance reply
- `B`: Deny tool call at Approval Gate, cancel plan, or open Stats / Cut Sheet
- `SELECT`: Toggle Instrument Panel Dark (inverted DMG) vs Classic Light DMG palette

## Screens

- **Title Screen** (`title`): Introduce Agent Chat '89 hardware envelope and controls.
- **Prompt Hub** (`menu`): Pick a prompt and optional route tier (AUTO/FAST/DEEP/RSCH).
- **Route Decision & Goal Plan** (`plan`): Show routed tier/confidence and animate 3-step execution progress.
- **Approval Gate** (`approve`): Pause consequential tool execution for explicit [A] Approve or [B] Deny.
- **Agent Reply & Citation** (`result`): Stream final reply via typewriter effect alongside numbered citation.
- **Instrument Stats & Cut Sheet** (`stats`): Display local counters (runs/approved/denied/tokens) and era cut summary.

## Kept (Direct Port) (5)

- **Typed Skill & Tier Router** (`typed_routing`, priority `core`, requires: `none`)
  - **Why:** Deterministic tier/confidence routing fits easily in 8-bit ROM tables and is central to the app's identity.
  - **Evidence:** `ARCHITECTURE.md §1, §5 (data-route-decision); packages/agent-core/src/router/`
- **Goal Plan & Step Progress** (`goal_plan_steps`, priority `core`, requires: `none`)
  - **Why:** 3-step plan progress with [OK]/[..] badges maps cleanly to a 20x18 DMG tile screen.
  - **Evidence:** `ARCHITECTURE.md §5 (data-plan, data-step); packages/agent-core/src/goals/`
- **Human-in-the-Loop Tool Approval Gate** (`approval_gate`, priority `core`, requires: `none`)
  - **Why:** Fail-closed human-in-the-loop [A] Approve / [B] Deny modal is the signature safety mechanic.
  - **Evidence:** `ARCHITECTURE.md §4, §5 (data-approval-request); packages/agent-core/src/security/`
- **Claim-Level Research Citations** (`claim_citations`, priority `core`, requires: `none`)
  - **Why:** Compact [1] source/note footer fits on the reply screen with zero network dependency.
  - **Evidence:** `ARCHITECTURE.md §5 (data-citation); packages/agent-core/src/research/`
- **Instrument Panel Dark/Light Theme Parity** (`theme_parity`, priority `enhance`, requires: `none`)
  - **Why:** DMG BGP_REG palette flip (0x1B vs 0xE4) delivers instant Dark Graphite vs Light DMG parity on SELECT.
  - **Evidence:** `ARCHITECTURE.md §7; packages/ui/src/tokens.ts`

## Compressed (Era-Scaled) (0)

- *(none)*

## Substituted (Era-Authentic Replacement) (4)

- **Freeform Prompt Composer** (`prompt_composer`, priority `core`, requires: `keyboard_full, high_res_text`)
  - **Retro form:** Curated 4-prompt D-Pad selector with LEFT/RIGHT tier override.
  - **Why:** Game Boy lacks a full QWERTY keyboard and high-res text editor; menu selection preserves rapid prompt flow.
  - **Evidence:** `apps/web/src/components/`
- **SSE UI Message Streaming** (`sse_streaming`, priority `core`, requires: `network`)
  - **Retro form:** Frame-paced character-by-character typewriter reveal with DMG APU Channel 1 blips.
  - **Why:** Game Boy has no network/HTTP SSE; typewriter rendering recreates streaming feedback locally.
  - **Evidence:** `ARCHITECTURE.md §1, §5; apps/agent/src/routes/`
- **Switchyard LLM Gateway** (`llm_gateway`, priority `core`, requires: `network`)
  - **Retro form:** Deterministic on-cartridge 8-bit agent table (plus meta 'PING CLOUD API' cut-sheet demo).
  - **Why:** Switchyard HTTP gateway requires network (unsupported on DMG-01).
  - **Evidence:** `README.md Quick start; packages/agent-core/src/llm.ts`
- **Prometheus, Grafana & OTel Telemetry** (`telemetry_obs`, priority `enhance`, requires: `network, multitasking`)
  - **Retro form:** Local Instrument Stats screen tracking runs, approvals, denials, and estimated tokens.
  - **Why:** Prometheus, Grafana, and OTel require network and multitasking; local counters preserve observability spirit.
  - **Evidence:** `README.md Quick start; packages/agent-core/src/obs/`

## Dropped (Out-of-Era / Unsupported) (4)

- **Postgres + pgvector Persistence** (`postgres_pgvector`, priority `enhance`, requires: `database, network`)
  - **Why:** Requires external database and network; cartridge session counters suffice for portable single-session demo.
  - **Evidence:** `ARCHITECTURE.md §1, §3; compose.dev.yml`
- **Redis Rate-Limit & Cache Store** (`redis_cache`, priority `flavor`, requires: `database, network`)
  - **Why:** Requires external database and network; single-user handheld has no distributed rate-limit need.
  - **Evidence:** `ARCHITECTURE.md §1; packages/agent-core/src/rateLimit.ts`
- **Inngest Durable Background Workflows** (`inngest_durable_runs`, priority `enhance`, requires: `network, multitasking`)
  - **Why:** Requires network and background multitasking; plans execute synchronously across VBlank frames.
  - **Evidence:** `ARCHITECTURE.md §1, §3; apps/agent/src/runs/`
- **<agent-chat> Shadow DOM Web Component** (`shadow_dom_embed`, priority `flavor`, requires: `browser_dom`)
  - **Why:** Requires browser DOM; cartridge is a standalone ROM.
  - **Evidence:** `README.md Layout; apps/embed/`
