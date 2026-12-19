# How Networking Dies

Networking is the first capability to go when a modern application is folded onto a cartridge. A socket assumes a host that is always reachable, an address book that is always resolvable, and a session that may outlive the current screen. A stock 8-bit or 16-bit console assumes none of those things: it boots into one program, owns one address space, and expects its world to be resident in ROM, RAM, or a writable save medium. The feature does not merely get smaller — the transport, the identity, the failure model, and the latency budget all have to be re-authored as local state.

## Mapped source-spec capability

`network` is the exact capability declared by `source-spec.schema.json`. It is the requirement behind features whose original form reads a remote service: SSE streams, HTTP gateways, durable job queues, telemetry exporters, multiplayer realms, and chat command relays. When a pack's `platform.yaml` has `capabilities.network: none`, none of those features may be kept or compressed; the era-legal dispositions are `substitute` (a local mechanism that preserves the feedback loop) or `drop` (when the loop has no single-player analogue). Note that the capability is a declaration about silicon and bus, not about a particular game — an external modem or a later add-on does not retroactively make the stock cartridge a networked machine.

## Era Substitutes

- **8-bit / handheld:** make the answer deterministic and on-cartridge. A fixed table of prompt replies, inventory items, or encounter seeds can reproduce the *shape* of a remote response without a transport. Local counters replace metrics exporters; a sprite-reveal typewriter replaces a streaming text channel; battery SRAM or seeded WRAM replaces a cloud save. The limitation is an advantage for the demo: every answer is reproducible, offline, and cheap enough to fit a frame budget.
- **16-bit / PC:** lean on the larger address space and richer I/O rather than a network. A PC-era cut can afford a local database file, a serial link, or a larger deterministic corpus, and can present transfer as an explicit menu action (insert disk, enter BBS offline pack) rather than an invisible background request. Earlier PC hardware may have a modem, but a *stock* platform capability of `network: none` still forbids pretending the socket is free; when it is not declared, model the workflow as batch exchange instead.
- **Text / teleprinter:** turn the request/response cycle into printed turns. The teleprinter view makes a local table lookup read like a dispatch and a reply: a line goes out, the print head advances, a line comes back. Pacing and ink are the feedback channel, so the absence of a socket becomes a deliberate narrative device rather than a missing feature.

## Shipped Examples

- `agent-chat-gb` (`gameboy`) substitutes `sse_streaming` with frame-paced character-by-character reveal and DMG Channel 1 blips, and substitutes `llm_gateway` with an on-cartridge deterministic agent table plus a cut-sheet cloud demo.
- `agent-chat-gb` substitutes `telemetry_obs` with a local Instrument Stats screen counting runs, approvals, denials, and estimated tokens.
- `agent-chat-gb` drops `postgres_pgvector` and `redis_cache`, whose rationale names external database and network requirements.
- `blockcraft-gb` (`gameboy`), `blockcraft-gbc` (`gbc`), and `blockcraft-snes` (`snes`) drop `multiplayer_realms`; the SNES plan names its one-player couch-cartridge focus, and the handheld plans name the single-player portable focus.
- `blockcraft-gb` and `blockcraft-snes` drop `chat_commands` for lack of keyboard and network.

These are the shipped dispositions in `showcases/*/demake-plan.yaml`; no additional networked showcase should be inferred from this essay.
