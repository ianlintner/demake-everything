# How Notifications Dies

Notifications are a service running in the background: a scheduler wakes, an event arrives, and a banner interrupts whatever the user was doing. A cartridge is a single foreground loop. There is no resident notification daemon, no wall clock that survives power loss unless the cartridge has one, and no safe way to interrupt VBlank work with an arbitrary callback. The demake keeps the *information* by moving it into the current screen, and keeps the *timing* only if the platform declares a real clock.

## Mapped source-spec capability

The exact source-spec capabilities are `multitasking` **and** `realtime_clock`. `multitasking` is required when a feature must keep running while the player is elsewhere (background jobs, durable runs, push delivery); `realtime_clock` is required when it must fire at a wall-clock time. Both appear in `schemas/source-spec.schema.json`. A pack with `multitasking: none` cannot keep a background worker; a pack with `realtime_clock: none` cannot keep a schedule. They must be handled separately: one can be substituted with synchronous frame-stepped work while the other is dropped or replaced by a game-local tick count.

## Era Substitutes

- **8-bit / handheld:** run the "background" work synchronously between frames. A VBlank-driven state machine advances one step per frame, so a long operation progresses while the game remains responsive without a second task. For timing, use a frame counter or a day/night phase flag rather than a wall clock: the player sees a badge change ("night", "step 2 of 3") and understands the schedule in game time. Battery-backed SRAM can hold the counter across sessions, but not calendar time.
- **16-bit / PC:** a PC-era cut may have a real-time clock chip and a larger scheduler, but a stock 16-bit game console generally does not. Where a clock exists, an alert can be a menu item that becomes available at a threshold; where it does not, keep the alert entirely in the simulated world (a character hands you a message when you enter a room). The important distinction is whether the capability is declared, not whether the era could theoretically have bought an add-on.
- **Text / teleprinter:** print the notification as an interleaf line. The teleprinter's pacing already creates natural pauses; a status line inserted between turns ("[EVENT] courier arrived") delivers the interrupt as text rather than as a banner. Because there is no background task, the event is queued and printed at the next safe boundary — which is exactly how a deterministic single-threaded program should behave.

## Shipped Examples

- `agent-chat-gb` (`gameboy`) substitutes `telemetry_obs` with a local Instrument Stats screen that tracks runs, approvals, denials, and estimated tokens; observability becomes something the player opens rather than something pushed at them.
- `agent-chat-gb` drops `inngest_durable_runs` with the explicit rationale that it requires network and background multitasking, and that plans execute synchronously across VBlank frames.
- `agent-chat-gb` drops `postgres_pgvector` and `redis_cache`; those removals also remove the server-side jobs that would have produced asynchronous work.
- `blockcraft-gb` (`gameboy`) compresses `day_night_cycle` into periodic BGP_REG palette shifts with a HUD indicator, and `blockcraft-snes` (`snes`) compresses its cycle into a six-step CGRAM swap over a two-minute day with SELECT-to-rest. These are game-local clocks, not wall-clock notifications.

**No shipped `realtime_clock` showcase exists today.** None of the current `showcases/*/demake-plan.yaml` files demakes a wall-clock-scheduled notification, so this essay cites only the shipped `multitasking` dispositions above and does not claim a clock-driven example that has not been built.
