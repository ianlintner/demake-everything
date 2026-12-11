"""Pure 1.0 -> 2.0 upgrade for the three IR documents (SPEC-V2 section 7)."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from dmk.verifiers import get_verifier

FORMAT_BY_TARGET = {"gameboy": "gb-dmg", "snes": "snes-lorom"}
VERIFIER_BY_TARGET = {"gameboy": "gb_dmg", "snes": "snes_lorom"}
FRAME_RATE_BY_TARGET = {"gameboy": 59.73, "snes": 60.10}


def _format_for(target: str) -> tuple[str, str]:
    """Look up a known target's format and verifier; fail loudly on an unknown one."""
    if target not in FORMAT_BY_TARGET:
        raise ValueError(f"cannot migrate unknown target '{target}': no 2.0 artifact format is defined")
    return FORMAT_BY_TARGET[target], VERIFIER_BY_TARGET[target]


ALIAS_PARADIGMS = {"tui": "text_grid", "vga": "bitmap", "win16": "window_gui", "workbench": "window_gui"}


def _upgrade_source(doc: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(doc)
    out["schema_version"] = "2.0"
    return out


def _upgrade_plan(doc: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(doc)
    out["schema_version"] = "2.0"
    artifact = out.pop("artifact")
    fmt, _ = _format_for(str(doc.get("target_id")))
    out["artifacts"] = [{
        "kind": "rom",
        "format": fmt,
        "path": artifact["rom_path"],
        "budget": {"max_kb": artifact["max_rom_kb"]},
    }]
    return out


def _upgrade_platform(doc: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(doc)
    out["schema_version"] = "2.0"
    hw = out["hardware"]
    max_kb = hw.pop("max_rom_kb")
    ext = out["toolchain"].pop("artifact_ext")
    fmt, verifier = _format_for(str(doc.get("id")))
    get_verifier(verifier)  # fail early on a missing verifier rather than write a broken pack
    out["artifacts"] = [{
        "kind": "rom", "format": fmt, "ext": ext, "verifier": verifier,
        "limits": {"max_kb": max_kb},
    }]
    inp = out["input"]
    pointer_bool = inp.pop("pointer", None)
    keyboard_bool = inp.pop("keyboard", None)
    caps = out["capabilities"]
    # A 1.0 file with the boolean device set to true still declares a device.
    # Give it a minimal inline 2.0 device so the capability cross-checks keep
    # passing after migration (1.0 files stay valid, SPEC-V2 section 7).
    if pointer_bool is True:
        pointer_caps = caps.get("pointer", "none")
        device = pointer_caps if pointer_caps in ("lightpen", "touch") else "mouse"
        inp["pointer"] = {"device": device, "buttons": []}
    if keyboard_bool is True:
        inp["keyboard"] = {"layout": "legacy", "keys": ["A..Z", "0..9", "RETURN"]}
    # Conversely, a device without its capability is upgraded to match.
    if "pointer" in inp and caps.get("pointer", "none") == "none":
        caps["pointer"] = inp["pointer"]["device"]
    if "keyboard" in inp and caps.get("keyboard_full", "none") == "none":
        caps["keyboard_full"] = "full"
    paradigm = out["display"].get("ui_paradigm")
    out["display"]["ui_paradigm"] = ALIAS_PARADIGMS.get(paradigm, paradigm)
    frame_rate = FRAME_RATE_BY_TARGET.get(doc.get("id"))
    if frame_rate is not None:
        out["timing"] = {"frame_rate_hz": frame_rate}
    return out


def upgrade(doc: dict[str, Any]) -> dict[str, Any]:
    """Upgrade a 1.0 document to 2.0 without mutating the input."""
    if not isinstance(doc, dict):
        raise ValueError("document must be a mapping")
    version = doc.get("schema_version")
    if version == "2.0":
        raise ValueError("document is already schema 2.0")
    if version != "1.0":
        raise ValueError(f"unsupported schema_version: {version!r}")
    keys = set(doc)
    if "features" in keys:
        return _upgrade_source(doc)
    if "target_id" in keys:
        return _upgrade_plan(doc)
    if "capabilities" in keys:
        return _upgrade_platform(doc)
    raise ValueError("cannot determine document kind for upgrade")
