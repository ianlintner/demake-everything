"""`dmk new-target`: write a new target pack from the template (SPEC-V2 section 5)."""
from __future__ import annotations

import re
import stat
from pathlib import Path

from dmk.rules.artifacts import KIND_KEYS

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates" / "target"
ID_RE = re.compile(r"^[a-z0-9-]+$")

# Per paradigm: display, input, keyboard_full, control, probe input.
_BUTTONS = "{buttons: [A, START]}"
_KEYBOARD = ("{keyboard: {layout: generic, keys: [A, ENTER], case: upper_only}}")
_PARADIGMS: dict[str, dict[str, str]] = {
    "tilemap": {"display": "{width: 160, height: 144, max_colors: 4, ui_paradigm: tilemap}"},
    "bitmap": {"display": "{width: 320, height: 200, max_colors: 4, ui_paradigm: bitmap}"},
    "window_gui": {"display": "{width: 640, height: 480, max_colors: 16, ui_paradigm: window_gui}"},
    "text_grid": {"display": "{columns: 40, rows: 25, charset: ascii, ui_paradigm: text_grid}", "keys": "1"},
    "block_form": {"display": "{columns: 40, rows: 25, charset: ascii, ui_paradigm: block_form}", "keys": "1"},
    "line_printer": {"display": "{columns: 72, charset: ascii-upper, ui_paradigm: line_printer}", "keys": "1"},
}


def _substitute(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _values(target_id: str, paradigm: str, artifact: str) -> dict[str, str]:
    spec = _PARADIGMS[paradigm]
    kind, _, fmt = artifact.partition(":")
    keyboard = "keys" in spec
    return {
        "id": target_id,
        "paradigm": paradigm,
        "display": spec["display"],
        "input": _KEYBOARD if keyboard else _BUTTONS,
        "keyboard_full": "limited" if keyboard else "none",
        "artifact_kind": kind,
        "artifact_format": fmt,
        "control": '{key: A, action: "probe input"}' if keyboard
        else '{button: A, action: "probe input"}',
        "probe_input": "a",
        "profile": "",
    }


def new_target(target_id: str, root: Path, paradigm: str = "tilemap",
               artifact: str = "rom:rom-image", profiles: list[str] | None = None) -> Path:
    """Write ``root/<target_id>`` from the template; refuse to overwrite."""
    if not ID_RE.fullmatch(target_id):
        raise ValueError(f"invalid target id '{target_id}': use lowercase letters, digits and hyphens")
    if paradigm not in _PARADIGMS:
        raise ValueError(f"unknown paradigm '{paradigm}' (one of: {', '.join(sorted(_PARADIGMS))})")
    kind, sep, fmt = artifact.partition(":")
    if not sep or not re.fullmatch(r"[a-z0-9-]+", fmt):
        raise ValueError(f"invalid artifact '{artifact}': use KIND:FORMAT, for example rom:gb-dmg")
    if kind not in KIND_KEYS:
        raise ValueError(f"invalid artifact kind '{kind}' (one of: {', '.join(sorted(KIND_KEYS))})")
    profiles = profiles or []
    for pid in profiles:
        if not ID_RE.fullmatch(pid):
            raise ValueError(f"invalid profile id '{pid}'")
    dest = root / target_id
    if dest.exists():
        raise FileExistsError(f"{dest} already exists; refusing to overwrite")

    values = _values(target_id, paradigm, artifact)
    dest.mkdir(parents=True)
    for src in sorted(TEMPLATE_DIR.rglob("*")):
        rel = src.relative_to(TEMPLATE_DIR)
        if src.is_dir() or rel.parts[0] == "profiles":
            continue
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(_substitute(src.read_text(encoding="utf-8"), values), encoding="utf-8")
        if out.suffix == ".sh":
            out.chmod(out.stat().st_mode | stat.S_IXUSR)
    for sub in ("build", "results"):
        (dest / "conformance" / sub).mkdir(exist_ok=True)

    if profiles:
        profile_tmpl = (TEMPLATE_DIR / "profiles" / "PROFILE.yaml.tmpl").read_text(encoding="utf-8")
        (dest / "profiles").mkdir()
        for pid in profiles:
            (dest / "profiles" / f"{pid}.yaml").write_text(
                _substitute(profile_tmpl, {**values, "profile": pid}), encoding="utf-8")
        platform = dest / "platform.yaml"
        text = platform.read_text(encoding="utf-8")
        # With profiles the display moves into each profile; the base keeps the rest.
        text = re.sub(r"^display: .*\n", "", text, flags=re.M)
        quoted = ", ".join(f'"{pid}"' for pid in profiles)
        text += f'profiles: [{quoted}]\ndefault_profile: "{profiles[0]}"\n'
        platform.write_text(text, encoding="utf-8")
        # One skeleton per profile: the plan selects them all and each gets its own path.
        plan_path = dest / "conformance" / "demake-plan.yaml"
        plan_text = plan_path.read_text(encoding="utf-8")
        plan_text = plan_text.replace("build/conformance.bin", "build/conformance-{profile}.bin")
        plan_text = plan_text.replace("artifacts:\n", f"profiles: [{quoted}]\nartifacts:\n", 1)
        plan_path.write_text(plan_text, encoding="utf-8")
    return dest
