# How Auth Dies

Authentication is a protocol between strangers: a credential is issued, stored, transported, and checked by a party that does not share your address space. A cartridge has no such party. Its owner is physically present, its save medium is physically controlled, and the only "login" the hardware understands is turning the console on. When a source feature requires `auth`, the demake has to replace the *guarantee* — that the right person is performing the right action — with something the era can actually enforce.

## Mapped source-spec capability

`auth` is the exact capability from `schemas/source-spec.schema.json`. It covers identity, sessions, token validation, account-scoped data, and authorization gates. Its sibling capability `network` is usually involved too, but they are distinct: a local password prompt can exist without a socket, while a network client may still be anonymous. On a stock pack where `auth: none`, a feature that depends on account identity cannot be kept; either the identity is replaced by a local, in-world gate or the feature is dropped with an explicit rationale.

## Era Substitutes

- **8-bit / handheld:** substitute presence for identity. A mode toggle, a save-file slot, an unlock flag in SRAM, or an in-world gatekeeper character answers "may I do this?" without a credential. The fail-closed approval gate is a good model: a modal `[A] Approve / [B] Deny` decision gives the human the safety function of a permission check while keeping the state on the cartridge. Passwords, if used at all, are content the player types into a menu, not secrets the machine transports.
- **16-bit / PC:** accounts become local profiles and explicit save slots. A 16-bit PC cut can maintain multiple user records on disk and ask which one to load, but that is still a local file gate, not remote identity. Per-profile permissions can be modelled as menu availability, and "sign out" becomes "return to title". A larger character set makes a passphrase entry screen plausible, yet the check is performed entirely by resident code.
- **Text / teleprinter:** render authorization as a printed challenge and response. The teleprinter can print a numbered badge, have the player answer a question, and then advance the print head only when the local rule passes. Because the transcript is visible, the reader sees exactly why access was granted or refused — a useful property that many invisible token checks lack.

## Shipped Examples

- `agent-chat-gb` (`gameboy`) keeps `approval_gate` as a fail-closed `[A] Approve / [B] Deny` modal; this is the shipped local substitute for human-in-the-loop permission decisions.
- `blockcraft-gb` (`gameboy`) and `blockcraft-gbc` (`gbc`) drop `multiplayer_realms` with a rationale that explicitly names both network and auth as unsupported; `blockcraft-snes` (`snes`) drops the same feature for the one-player couch-cartridge cut.
- `agent-chat-gb` keeps `claim_citations` as a compact `[1]` source footer, demonstrating that an audit trail can survive without an authenticated remote service.

There is no shipped account-login showcase among the current `showcases/*/demake-plan.yaml` files; an essay-style login screen would be invented and is therefore not claimed here.
