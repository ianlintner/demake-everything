"""Generate human-readable CUTSHEET.md from validated demake IR."""
from __future__ import annotations

from pathlib import Path

from dmk.rules.artifacts import first_rom
from dmk.validator import load_showcase_ir

ACTION_HEADERS = [
    ("keep", "Kept (Direct Port)"),
    ("compress", "Compressed (Era-Scaled)"),
    ("substitute", "Substituted (Era-Authentic Replacement)"),
    ("drop", "Dropped (Out-of-Era / Unsupported)"),
]


def render_cutsheet(showcase_dir: Path, targets_dir: Path | None = None) -> str:
    source, plan, platform = load_showcase_ir(showcase_dir, targets_dir=targets_dir)

    feats = {f["id"]: f for f in source["features"]}
    rom = first_rom(plan["artifacts"])
    max_kb = rom.get("budget", {}).get("max_kb") if rom else 0
    if rom and max_kb is None:
        max_kb = next(
            (a.get("limits", {}).get("max_kb", 0) for a in platform.get("artifacts", [])
             if a.get("kind") == "rom" and a.get("format") == rom.get("format")),
            0,
        )
    grouped: dict[str, list[dict]] = {k: [] for k, _ in ACTION_HEADERS}
    for disp in plan["dispositions"]:
        grouped[disp["action"]].append(disp)

    lines = [
        f"# Demake Cut Sheet — {plan['title']}",
        "",
        f"- **Modern Source:** `{source['name']}` (`{source['source']['ref']}`)",
        f"- **Retro Target:** {platform['name']} ({platform['era']})",
        f"- **Hardware Envelope:** {platform['hardware']['cpu']}, {platform['hardware']['ram_kb']} KB RAM, "
        f"{platform['display']['width']}x{platform['display']['height']} ({platform['display']['max_colors']} colors), "
        f"max {max_kb} KB ROM",
        f"- **Feature Triage:** {len(grouped['keep'])} kept · {len(grouped['compress'])} compressed · "
        f"{len(grouped['substitute'])} substituted · {len(grouped['drop'])} dropped",
        "",
        "## Controls",
        "",
    ]
    for ctrl in plan["controls"]:
        device, value = next(
            ((field, ctrl[field]) for field in ("button", "key", "pointer", "text")
             if field in ctrl),
            ("button", "?"),
        )
        lines.append(f"- `{value}` ({device}): {ctrl['action']}" if device != "button"
                     else f"- `{value}`: {ctrl['action']}")

    lines.extend(["", "## Screens", ""])
    for scr in plan["screens"]:
        lines.append(f"- **{scr['title']}** (`{scr['id']}`): {scr['purpose']}")

    for action, heading in ACTION_HEADERS:
        items = grouped[action]
        lines.extend(["", f"## {heading} ({len(items)})", ""])
        if not items:
            lines.append("- *(none)*")
            continue
        for disp in items:
            feat = feats[disp["feature_id"]]
            req = ", ".join(feat["requires"]) if feat["requires"] else "none"
            lines.append(f"- **{feat['name']}** (`{feat['id']}`, priority `{feat['priority']}`, requires: `{req}`)")
            if disp.get("era_replacement"):
                lines.append(f"  - **Retro form:** {disp['era_replacement']}")
            lines.append(f"  - **Why:** {disp['rationale']}")
            lines.append(f"  - **Evidence:** `{feat['evidence']}`")

    lines.append("")
    return "\n".join(lines)
