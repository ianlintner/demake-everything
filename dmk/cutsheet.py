"""Generate human-readable CUTSHEET.md from validated demake IR."""
from __future__ import annotations

from pathlib import Path

from dmk.rules.artifacts import first_rom
from dmk.validator import load_target_platform, load_yaml

ACTION_HEADERS = [
    ("keep", "Kept (Direct Port)"),
    ("compress", "Compressed (Era-Scaled)"),
    ("substitute", "Substituted (Era-Authentic Replacement)"),
    ("drop", "Dropped (Out-of-Era / Unsupported)"),
]


def render_cutsheet(showcase_dir: Path, targets_dir: Path | None = None) -> str:
    source = load_yaml(showcase_dir / "source-spec.yaml")
    plan = load_yaml(showcase_dir / "demake-plan.yaml")
    _, platform = load_target_platform(plan["target_id"], targets_dir=targets_dir)

    feats = {f["id"]: f for f in source["features"]}
    rom = first_rom(plan["artifacts"])
    max_kb = rom["budget"]["max_kb"] if rom and "budget" in rom else 0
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
        lines.append(f"- `{ctrl['button']}`: {ctrl['action']}")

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
