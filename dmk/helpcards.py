"""Printable help cards derived from a resolved demake showcase IR.

The browser key legends are pinned to the actual bindings shipped in the
web hub; targets without a verified binding get an explicit fallback legend
instead of a claim about keys the hub does not map.
"""
from __future__ import annotations

import html
from typing import Any

TAB_SELECT_NOTE = (
    "Tab acts as SELECT only when #gb-canvas has focus; "
    "otherwise Tab traverses UI controls"
)


def _legend(pairs: list[tuple[str, str]], *, note: str | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for physical, target_input in pairs:
        row: dict[str, Any] = {"physical": physical, "target_input": target_input}
        if note is not None:
            row["note"] = note
        rows.append(row)
    return rows


_GAMEBOY_PAIRS = [
    ("ArrowUp", "UP"), ("KeyW", "UP"),
    ("ArrowDown", "DOWN"), ("KeyS", "DOWN"),
    ("ArrowLeft", "LEFT"), ("KeyA", "LEFT"),
    ("ArrowRight", "RIGHT"), ("KeyD", "RIGHT"),
    ("KeyX", "A"), ("KeyJ", "A"),
    ("KeyZ", "B"), ("KeyK", "B"),
    ("Enter", "START"),
    ("ShiftLeft", "SELECT"), ("ShiftRight", "SELECT"), ("Tab", "SELECT"),
]
_GAMEBOY_LEGEND = [
    row | ({"note": TAB_SELECT_NOTE} if row["physical"] == "Tab" else {})
    for row in _legend(_GAMEBOY_PAIRS)
]
_SNES_LEGEND = _legend([
    ("ArrowUp", "UP"), ("ArrowDown", "DOWN"),
    ("ArrowLeft", "LEFT"), ("ArrowRight", "RIGHT"),
    ("KeyX", "B"), ("KeyZ", "A"), ("KeyS", "Y"), ("KeyA", "X"),
    ("KeyQ", "L"), ("KeyE", "R"),
    ("Enter", "START"), ("ShiftLeft", "SELECT"), ("ShiftRight", "SELECT"),
])

TARGET_KEY_LEGENDS: dict[str, list[dict[str, Any]]] = {
    "gameboy": _GAMEBOY_LEGEND,
    "gbc": _GAMEBOY_LEGEND,
    "snes": _SNES_LEGEND,
}

_INPUT_TYPES = ("button", "key", "pointer", "text")
_DEVICE_KINDS = {"button": "gamepad", "key": "keyboard",
                 "pointer": "pointer", "text": "text"}


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def build_help_card(source: dict[str, Any], plan: dict[str, Any],
                    platform: dict[str, Any]) -> dict[str, Any]:
    """Build one schema-valid help card from an already-resolved showcase IR.

    ``source`` is part of the reader-facing API but contributes no card field:
    the card schema is closed and only describes the demake plan and platform.
    """
    _ = source  # accepted for signature symmetry with load_showcase_ir callers
    target_id = plan["target_id"]
    controls: list[dict[str, Any]] = []
    quick_commands: list[dict[str, Any]] = []
    kinds: set[str] = set()
    for control in plan["controls"]:
        for kind in _INPUT_TYPES:
            if kind in control:
                value = control[kind]
                kinds.add(kind)
                controls.append({"input": str(value), "input_type": kind,
                                 "action": control["action"]})
                if kind in ("key", "text"):
                    command = str(value) if kind == "key" else "text:" + str(value)
                    quick_commands.append({"command": command,
                                           "summary": control["action"]})
                break
        else:
            raise ValueError("help card control has no button/key/pointer/text input")
    if not kinds:
        raise ValueError("help card plan has no recognised controls")
    if len(kinds) > 1:
        device_kind = "mixed"
    else:
        device_kind = _DEVICE_KINDS[next(iter(kinds))]

    target_legend = TARGET_KEY_LEGENDS.get(target_id)
    if target_legend is None:
        key_legend = [
            {"physical": "Target input (no browser binding)",
             "target_input": str(c["input"]),
             "note": f"Fallback legend for {target_id}: no browser key mapping asserted"}
            for c in controls
        ]
    else:
        key_legend = [dict(row) for row in target_legend]

    return {
        "schema_version": "1.0",
        "id": plan["id"],
        "title": plan["title"],
        "target_id": target_id,
        "target_name": platform["name"],
        "era": platform["era"],
        "wiki_url": f"wiki/platforms/{target_id}.html",
        "device_kind": device_kind,
        "controls": controls,
        "key_legend": key_legend,
        "quick_commands": quick_commands,
        "screens": [
            {"id": s["id"], "title": s["title"], "purpose": s["purpose"]}
            for s in plan["screens"]
        ],
    }


def render_help_card_html(card: dict[str, Any], *,
                          css_href: str = "../../style.css",
                          home_href: str = "../../index.html",
                          showcase_slug: str | None = None) -> str:
    """Render a self-contained printable card page; all values are escaped."""
    wiki_rel = card["wiki_url"]
    platform_href = "../" + wiki_rel[len("wiki/"):] if wiki_rel.startswith("wiki/") else wiki_rel
    home_target = home_href + "#" + showcase_slug if showcase_slug else home_href
    nav = (
        '<nav class="help-card-nav">'
        f'<link rel="stylesheet" href="{_esc(css_href)}">'
        f'<a href="{_esc(home_target)}">Showcase Hub</a>'
        f'<a href="{_esc(platform_href)}">{_esc(card["target_name"])} platform wiki</a>'
        '</nav>'
    )
    parts = [
        '<article class="card help-card">',
        f'<h1>{_esc(card["title"])} — Help Card</h1>',
        f'<p class="help-card-platform">{_esc(card["target_name"])} · '
        f'{_esc(card["era"])} · {_esc(card["device_kind"])} controls</p>',
    ]
    controls = "".join(
        '<tr class="help-card-control">'
        f'<td>{_esc(c["input"])}</td><td>{_esc(c["input_type"])}</td>'
        f'<td>{_esc(c["action"])}</td></tr>'
        for c in card["controls"]
    )
    parts.append('<h2>Controls</h2><table class="ctrl-table">'
                 '<thead><tr><th>Input</th><th>Type</th><th>Action</th></tr></thead>'
                 f'<tbody>{controls}</tbody></table>')
    legend = "".join(
        '<tr class="help-card-control">'
        f'<td>{_esc(row["physical"])}</td><td>{_esc(row["target_input"])}</td>'
        f'<td>{_esc(row.get("note", ""))}</td></tr>'
        for row in card["key_legend"]
    )
    parts.append('<h2>Key Legend</h2><table class="ctrl-table">'
                 '<thead><tr><th>Physical</th><th>Target input</th><th>Note</th></tr></thead>'
                 f'<tbody>{legend}</tbody></table>')
    commands = "".join(
        '<li class="help-card-command">'
        f'<code>{_esc(c["command"])}</code> — {_esc(c["summary"])}</li>'
        for c in card["quick_commands"]
    ) or "<li>None</li>"
    parts.append(f'<h2>Quick Commands</h2><ul>{commands}</ul>')
    screens = "".join(
        '<li class="help-card-command">'
        f'<strong>{_esc(s["title"])}</strong> ({_esc(s["id"])}): '
        f'{_esc(s["purpose"])}</li>'
        for s in card["screens"]
    )
    parts.append(f'<h2>Screens</h2><ul>{screens}</ul>')
    parts.append(f'<p class="help-card-id">Card {_esc(card["id"])} · '
                 f'{_esc(card["title"])} · schema {_esc(card["schema_version"])}</p>')
    parts.append('</article>')
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>{_esc(card["title"])} — Help Card</title>\n'
        f'<link rel="stylesheet" href="{_esc(css_href)}">\n</head>\n<body>\n'
        f'{nav}\n<main class="wiki-main">\n' + "\n".join(parts) +
        '\n</main>\n</body>\n</html>\n'
    )
