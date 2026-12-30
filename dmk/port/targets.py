"""Destination pack validation and inspect rows for `dmk port inspect`."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from dmk import conformance
from dmk.art.pack import resolve_pack_format
from dmk.paths import confined, confined_tree
from dmk.rules.artifacts import first_rom
from dmk.rules.profiles import (effective_platform, load_profiles,
                                validate_build_env)
from dmk.validator import (load_target_platform, load_yaml, validate_schema)
from dmk.web import TARGET_PLAYERS

_UNLISTED = (("toolchain", "missing toolchain pin"),
             ("no conformance", "missing conformance evidence"),
             ("no result", "missing conformance evidence"),
             ("artifact", "artifact mismatch"),
             ("malformed", "unreadable conformance data"),
             ("unreadable", "unreadable conformance data"))


def _row(tid, profile, status, reason, nxt, caps):
    return {"id": tid, "profile": profile, "status": status, "reason": reason,
            "next": nxt, "capabilities": caps, "sdk": "not_measured",
            "build": "not_measured", "gameplay": "not_measured", "work": []}


def _null_row(tid, status, reason, nxt):
    return _row(tid, None, status, reason, nxt, None)


def _sanitize_unlisted(reason: str) -> str:
    low = str(reason).lower()
    for key, cat in _UNLISTED:
        if key in low:
            return cat
    return "unreadable conformance data"


def _caps(tid: str, eff: dict, warnings: list[str]) -> dict[str, Any]:
    try:
        art_format = resolve_pack_format(eff)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        art_format = None
        warnings.append(f"pack {tid}: unsupported art format ({exc.__class__.__name__})")
    display = eff.get("display") if isinstance(eff.get("display"), dict) else {}
    inp = eff.get("input") if isinstance(eff.get("input"), dict) else {}
    arts = eff.get("artifacts") if isinstance(eff.get("artifacts"), list) else []
    caps = eff.get("capabilities") if isinstance(eff.get("capabilities"), dict) else {}
    return {"display": display, "input": inp, "artifacts": arts,
            "capabilities": caps, "art_format": art_format,
            "player": TARGET_PLAYERS.get(tid, "none")}


def _validate_pack(pack: Path, tid: str) -> tuple[dict | None, list[str]]:
    """Return (base, errors); base None means invalid/bad_pack."""
    label = f"targets/{tid}/platform.yaml"
    try:
        raw = load_yaml(pack / "platform.yaml")
    except (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError):
        return None, [f"[{label}] cannot read platform.yaml"]
    if not isinstance(raw, dict):
        return None, [f"[{label}] platform.yaml must contain a mapping"]
    version = str(raw.get("schema_version", ""))
    errors: list[str] = []
    if version == "1.0":
        errors.extend(validate_schema(dict(raw), "platform-spec", label, version="1.0"))
    elif version != "2.0":
        return None, [f"[{label}] unsupported schema_version {version!r}"]
    if errors:
        return None, errors
    try:
        platform_path, base = load_target_platform(tid, targets_dir=pack.parent)
    except (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as exc:
        return None, [f"[{label}] cannot load platform: {exc.__class__.__name__}"]
    if base.get("id") != tid:
        return None, [f"[{label}] id mismatch"]
    errors.extend(validate_schema(base, "platform-spec", label))
    if isinstance(base.get("build_env"), dict):
        errors.extend(validate_build_env(base["build_env"], label))
    elif base.get("build_env") is not None:
        errors.append(f"[{label}] build_env must be an object")
    loaded: dict = {}
    declared = base.get("profiles") or []
    if declared:
        try:
            loaded = load_profiles(base, platform_path, errors)
        except (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as exc:
            errors.append(f"[{label}] profiles: {exc.__class__.__name__}")
    for pid in declared:
        if not isinstance(pid, str) or not pid:
            errors.append(f"[{label}] unsafe profile id")
            continue
        try:
            merged = effective_platform(base, pid, platform_path=platform_path, profiles=loaded)
            if not merged.get("display"):
                errors.append(f"[{pid}] display: every profile must supply a complete display")
            errors.extend(validate_schema(merged, "platform-spec", label))
        except (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as exc:
            errors.append(f"[{pid}] {exc.__class__.__name__}")
    if not declared and not base.get("display"):
        errors.append(f"[{label}] display: pack must supply a complete display")
    return (None, errors) if errors else (base, [])


def inspect_targets(ids: list[str], root: Path) -> tuple[list[dict], list[str]]:
    rows: list[dict] = []
    warnings: list[str] = []
    for tid in ids:
        pack = root / tid
        if pack.is_symlink():
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            warnings.append(f"pack {tid}: pack root is a symlink")
            continue
        try:
            os.lstat(pack)
        except FileNotFoundError:
            rows.append(_null_row(tid, "missing", "no_pack", "author and qualify a pack"))
            continue
        except OSError:
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            continue
        if not pack.is_dir():
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            continue
        try:
            confined_tree(pack)
        except (ValueError, OSError):
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            continue
        if not (pack / "platform.yaml").is_file():
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            continue
        try:
            confined(pack / "platform.yaml", pack)
        except ValueError:
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            continue
        base, errors = _validate_pack(pack, tid)
        if base is None:
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            for e in errors:
                warnings.append(f"pack {tid}: invalid: {e}")
            continue
        try:
            listed, reason = conformance.pack_status(pack)
        except Exception:  # pack_status fails closed, but never propagate
            listed, reason = False, "unreadable conformance data"
        if not listed:
            rows.append(_null_row(tid, "unlisted", "no_receipt", "obtain passing conformance"))
            warnings.append(f"pack {tid}: unlisted: {_sanitize_unlisted(reason)}")
            continue
        try:
            platform_path, _ = load_target_platform(tid, targets_dir=root)
        except Exception:
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            continue
        loaded = load_profiles(base, platform_path, []) if base.get("profiles") else {}
        pids: list[str | None] = list(base.get("profiles") or [None])
        for pid in pids:
            try:
                eff = (effective_platform(base, pid, platform_path=platform_path, profiles=loaded)
                       if pid is not None else base)
            except (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError):
                rows = [r for r in rows if r["id"] != tid]
                rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
                break
            caps = _caps(tid, eff, warnings)
            arts = eff.get("artifacts") if isinstance(eff.get("artifacts"), list) else []
            if first_rom(arts) is None:
                rows.append(_row(tid, pid, "ineligible", "no_rom", "use non-ROM workflow", caps))
            else:
                rows.append(_row(tid, pid, "listed", "static_only",
                                 "review feature and control choices", caps))
    return rows, warnings
