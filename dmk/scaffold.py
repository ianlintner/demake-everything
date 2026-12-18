"""`dmk new-target`: write a new target pack from the template (SPEC-V2 section 5)."""
from __future__ import annotations

import re
import stat
from pathlib import Path

from dmk.rules.artifacts import KIND_KEYS

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates" / "target"
ID_RE = re.compile(r"^[a-z0-9-]+$")

# Per paradigm: display, input, keyboard_full, control, probe input, artifact, timing.
_BUTTONS = "{buttons: [A, START]}"
_KEYBOARD = ("{keyboard: {layout: generic, keys: [A, ENTER], case: upper_only}}")
_DEFAULT_TIMING = "{boot_seconds: 5}"
_LINE_PRINTER_TIMING = "{boot_seconds: 5, chars_per_second: 10}"
_PARADIGMS: dict[str, dict[str, str]] = {
    "tilemap": {"display": "{width: 160, height: 144, max_colors: 4, ui_paradigm: tilemap}"},
    "bitmap": {"display": "{width: 320, height: 200, max_colors: 4, ui_paradigm: bitmap}"},
    "window_gui": {"display": "{width: 640, height: 480, max_colors: 16, ui_paradigm: window_gui}"},
    "text_grid": {"display": "{columns: 40, rows: 25, charset: ascii, ui_paradigm: text_grid}",
                  "keys": "1", "columns": "40", "charset": "ascii"},
    "block_form": {"display": "{columns: 40, rows: 25, charset: ascii, ui_paradigm: block_form}",
                   "keys": "1", "columns": "40", "charset": "ascii"},
    "line_printer": {
        "display": "{columns: 72, charset: ascii-upper, ui_paradigm: line_printer}",
        "keys": "1", "columns": "72", "charset": "ascii-upper",
        "artifact": "transcript:tty-text",
        "timing": _LINE_PRINTER_TIMING,
    },
}


def default_artifact(paradigm: str) -> str:
    """The artifact a paradigm scaffolds when --artifact is not given."""
    return _PARADIGMS[paradigm].get("artifact", "rom:rom-image")


def _substitute(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _values(target_id: str, paradigm: str, artifact: str) -> dict[str, str]:
    spec = _PARADIGMS[paradigm]
    kind, _, fmt = artifact.partition(":")
    keyboard = "keys" in spec
    line_printer = paradigm == "line_printer"
    ext = ".txt" if kind == "transcript" else ".bin"
    verifier = "transcript_text" if kind == "transcript" else "size_only"
    if kind == "transcript":
        # Width and charset come from the paradigm's own display, not from a
        # line_printer constant: a text_grid transcript has 40 columns / ascii.
        width = re.search(r"\bwidth: (\d+)", spec["display"])
        columns = spec.get("columns") or (width.group(1) if width else None)
        charset = spec.get("charset")
        fields = [f"max_columns: {columns}"] if columns else []
        if charset:
            fields.append(f"charset: {charset}")
        limits = "{" + ", ".join(fields) + "}" if fields else "{max_lines: 200}"
    else:
        limits = "{max_kb: 32}"
    return {
        "id": target_id,
        "paradigm": paradigm,
        "display": spec["display"],
        "input": _KEYBOARD if keyboard else _BUTTONS,
        "keyboard_full": "limited" if keyboard else "none",
        "artifact_kind": kind,
        "artifact_format": fmt,
        "artifact_ext": ext,
        "artifact_verifier": verifier,
        "artifact_path": f"build/conformance{ext}",
        "artifact_limits": limits,
        "timing": spec.get("timing", _DEFAULT_TIMING),
        "timing_sources": "- `timing.chars_per_second`: TODO placeholder rate; cite the device clock before shipping"
                          if line_printer else "",
        "probe_input_text": "A",
        "control": '{key: A, action: "probe input"}' if keyboard
        else '{button: A, action: "probe input"}',
        "probe_input": "a",
        "profile": "",
    }


def new_target(target_id: str, root: Path, paradigm: str = "tilemap",
               artifact: str | None = None, profiles: list[str] | None = None) -> Path:
    """Write ``root/<target_id>`` from the template; refuse to overwrite."""
    if not ID_RE.fullmatch(target_id):
        raise ValueError(f"invalid target id '{target_id}': use lowercase letters, digits and hyphens")
    if paradigm not in _PARADIGMS:
        raise ValueError(f"unknown paradigm '{paradigm}' (one of: {', '.join(sorted(_PARADIGMS))})")
    artifact = artifact or default_artifact(paradigm)
    kind, sep, fmt = artifact.partition(":")
    if not sep or not re.fullmatch(r"[a-z0-9-]+", fmt):
        raise ValueError(f"invalid artifact '{artifact}': use KIND:FORMAT, for example rom:gb-dmg")
    if kind not in KIND_KEYS:
        raise ValueError(f"invalid artifact kind '{kind}' (one of: {', '.join(sorted(KIND_KEYS))})")
    if paradigm == "line_printer" and kind != "transcript":
        raise ValueError("line_printer packs need a transcript artifact: a line_printer scaffold "
                         "must produce a transcript (SPEC-V2 section 2); use transcript:tty-text")
    profiles = profiles or []
    for pid in profiles:
        if not ID_RE.fullmatch(pid):
            raise ValueError(f"invalid profile id '{pid}'")
    dest = root / target_id
    if dest.exists():
        raise FileExistsError(f"{dest} already exists; refusing to overwrite")

    values = _values(target_id, paradigm, artifact)
    plan_template = (TEMPLATE_DIR / "conformance" / "demake-plan-line-printer.yaml"
                     if paradigm == "line_printer"
                     else TEMPLATE_DIR / "conformance" / "demake-plan.yaml")
    dest.mkdir(parents=True)
    for src in sorted(TEMPLATE_DIR.rglob("*")):
        rel = src.relative_to(TEMPLATE_DIR)
        if src.is_dir() or rel.parts[0] == "profiles":
            continue
        if src.name.startswith("demake-plan-line-printer.yaml"):
            continue
        if src.name == "demake-plan.yaml":
            src = plan_template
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
        # One skeleton per profile: insert {profile} into whichever artifact
        # path the paradigm's template declared (.bin for ROM-era packs,
        # .txt for line_printer transcripts).
        plan_path = dest / "conformance" / "demake-plan.yaml"
        plan_text = plan_path.read_text(encoding="utf-8")
        plan_text = re.sub(
            r'(path: "build/conformance)([^"]*)(")',
            lambda m: f'{m.group(1)}-{{profile}}{m.group(2)}{m.group(3)}',
            plan_text, count=1,
        )
        plan_text = plan_text.replace("artifacts:\n", f"profiles: [{quoted}]\nartifacts:\n", 1)
        plan_path.write_text(plan_text, encoding="utf-8")
    return dest
