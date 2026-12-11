"""Input-model rules (SPEC-V2 section 1)."""
from __future__ import annotations

import re
from typing import Any, Mapping

NAME_RE = re.compile(r"^[A-Z0-9][A-Z0-9_]*$")
RANGE_RE = re.compile(r"^([A-Z0-9])[A-Z0-9_]*\.\.([A-Z0-9])[A-Z0-9_]*$")


def expand_key(key: str) -> list[str]:
    """Expand one key name or a numeric/letter range such as F1..F10."""
    if ".." not in key:
        return [key]
    start, end = key.split("..", 1)
    if not NAME_RE.fullmatch(start) or not NAME_RE.fullmatch(end):
        raise ValueError(f"invalid key range '{key}'")
    if start == end:
        return [start]
    # A..Z style letter ranges have no digits.
    if len(start) == len(end) == 1 and start.isalpha() and end.isalpha():
        if end < start:
            raise ValueError(f"descending key range '{key}'")
        return [chr(n) for n in range(ord(start), ord(end) + 1)]
    # Split an alphabetic prefix from the trailing decimal digits. Using a
    # character-wise common prefix breaks ranges like F1..F10 (prefix "F1").
    match = re.fullmatch(r"([A-Z][A-Z0-9_]*?|)([0-9]+)", start)
    if match is None:
        raise ValueError(f"invalid key range '{key}'")
    prefix, a = match.groups()
    if not end.startswith(prefix):
        raise ValueError(f"invalid key range '{key}'")
    b = end[len(prefix):]
    if not (b.isdigit() and NAME_RE.fullmatch(end)):
        raise ValueError(f"invalid key range '{key}'")
    if int(b) < int(a):
        raise ValueError(f"descending key range '{key}'")
    width = len(a)
    return [f"{prefix}{n:0{width}d}" for n in range(int(a), int(b) + 1)]


def expanded_keys(keys: list[str]) -> set[str]:
    out: set[str] = set()
    for key in keys:
        out.update(expand_key(key))
    return out


def parse_chord(value: str) -> list[list[str]]:
    """Chord grammar: '+' presses together, '/' gives alternatives ('+' binds tighter)."""
    return [[part.strip() for part in alternative.split("+")] for alternative in value.split("/")]


def validate_controls(controls: list[Mapping[str, Any]], platform: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    inp = platform.get("input", {})
    caps = platform.get("capabilities", {})
    buttons = set(inp.get("buttons", []))
    keyboard = inp.get("keyboard")
    try:
        keys = expanded_keys(keyboard["keys"]) if keyboard else set()
    except ValueError as exc:
        keys = set()
        errors.append(f"input.keyboard.keys: {exc}")
    aliases = keyboard.get("aliases", {}) if keyboard else {}
    pointer = inp.get("pointer")
    pointer_buttons = set(pointer.get("buttons", [])) if pointer else set()
    layout = keyboard.get("layout") if keyboard else "none"
    pack = platform.get("id", "target")

    if keyboard and caps.get("keyboard_full", "none") == "none":
        errors.append("input.keyboard: requires capabilities.keyboard_full other than 'none'")
    if pointer and caps.get("pointer", "none") == "none":
        errors.append("input.pointer: requires capabilities.pointer other than 'none'")
    if caps.get("keyboard_full", "none") != "none" and not keyboard:
        errors.append("capabilities.keyboard_full: requires input.keyboard")
    if caps.get("pointer", "none") != "none" and not pointer:
        errors.append("capabilities.pointer: requires input.pointer")
    if pointer and "MOVE" in pointer_buttons:
        errors.append("input.pointer.buttons: MOVE is reserved for pointer motion")

    for index, ctrl in enumerate(controls):
        for field in ("button", "key", "pointer", "text"):
            if field not in ctrl:
                continue
            loc = f"controls[{index}].{field}"
            value = ctrl[field]
            if field == "button":
                if not buttons:
                    errors.append(f"{loc}: {pack} has no buttons")
                    continue
                for chord in parse_chord(value):
                    for part in chord:
                        if part not in buttons:
                            errors.append(
                                f"{loc}: '{value}' is not a valid button control on {platform['name']}: "
                                f"'{part}' is not a button (valid: {sorted(buttons)})"
                            )
            elif field == "key":
                for chord in parse_chord(value):
                    for part in chord:
                        physical = aliases.get(part, part)
                        if physical not in keys:
                            device = f"layout {layout}" if keyboard else pack
                            errors.append(f"{loc}: '{part}' is not a key on {device}")
            elif field == "pointer":
                if not pointer:
                    errors.append(f"{loc}: {pack} has no pointer")
                elif value != "MOVE" and value not in pointer_buttons:
                    errors.append(f"{loc}: '{value}' is not a pointer button on {pack}")
            elif field == "text":
                if not keyboard:
                    errors.append(f"{loc}: {pack} has no keyboard")
                elif platform.get("display", {}).get("charset") is None:
                    errors.append(f"{loc}: platform display has no charset to check free text against")
            break
    return errors
