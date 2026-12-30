"""Destination pack validation and inspect rows for `dmk port inspect`."""
from __future__ import annotations

import math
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

_EXC = (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError)


def _row(tid, profile, status, reason, nxt, caps):
    return {"id": tid, "profile": profile, "status": status, "reason": reason,
            "next": nxt, "capabilities": caps, "sdk": "not_measured",
            "build": "not_measured", "gameplay": "not_measured", "work": []}


def _null_row(tid, status, reason, nxt):
    return _row(tid, None, status, reason, nxt, None)


def _sanitize_unlisted(reason) -> str:
    r = str(reason or "")
    if r.startswith("toolchain is not pinned"):
        return "missing toolchain pin"
    if r.startswith("no conformance/") or r.startswith("no result for"):
        return "missing conformance evidence"
    if r.startswith("malformed") or ": malformed" in r:
        return "unreadable conformance data"
    if r.startswith("unreadable"):
        return "unreadable conformance data"
    return "unreadable conformance data"


def _plain(v):
    """JSON-safe plain values only; anything else becomes None."""
    if v is None or isinstance(v, (str, bool)):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items() if isinstance(k, str)}
    return None


def _caps(tid: str, eff: dict, warnings: list[str]) -> dict[str, Any]:
    try:
        art_format = resolve_pack_format(eff)
        if not isinstance(art_format, str):
            art_format = None
    except Exception:
        art_format = None
        warnings.append(f"pack {tid}: unsupported art format")
    return {
        "display": _plain(eff.get("display")) if isinstance(eff.get("display"), dict) else {},
        "input": _plain(eff.get("input")) if isinstance(eff.get("input"), dict) else {},
        "artifacts": _plain(eff.get("artifacts")) if isinstance(eff.get("artifacts"), list) else [],
        "capabilities": _plain(eff.get("capabilities")) if isinstance(eff.get("capabilities"), dict) else {},
        "art_format": art_format, "player": TARGET_PLAYERS.get(tid, "none")}


def _validate_pack(pack: Path, tid: str) -> dict | None:
    """Return base platform dict if valid, else None (invalid/bad_pack)."""
    try:
        raw = load_yaml(pack / "platform.yaml")
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    version = str(raw.get("schema_version", ""))
    try:
        if version == "1.0":
            if validate_schema(dict(raw), "platform-spec", f"targets/{tid}/platform.yaml", version="1.0"):
                return None
        elif version != "2.0":
            return None
        platform_path, base = load_target_platform(tid, targets_dir=pack.parent)
    except Exception:
        return None
    if not isinstance(base, dict) or base.get("id") != tid:
        return None
    try:
        if validate_schema(base, "platform-spec", f"targets/{tid}/platform.yaml"):
            return None
        build_env = base.get("build_env")
        if build_env is not None:
            if not isinstance(build_env, dict) or any(not isinstance(k, str) for k in build_env):
                return None
            if validate_build_env(build_env, f"targets/{tid}/platform.yaml"):
                return None
    except Exception:
        return None
    declared = base.get("profiles")
    if declared is None:
        declared = []
    if not isinstance(declared, list) or any(not isinstance(p, str) or not p for p in declared):
        return None
    try:
        loaded = load_profiles(base, platform_path, []) if declared else {}
        for pid in declared:
            merged = effective_platform(base, pid, platform_path=platform_path, profiles=loaded)
            if not merged.get("display"):
                return None
            if validate_schema(merged, "platform-spec", f"targets/{tid}/platform.yaml"):
                return None
    except Exception:
        return None
    if not declared and not base.get("display"):
        return None
    return base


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
            confined(pack / "platform.yaml", pack)
            if not (pack / "platform.yaml").is_file():
                raise ValueError
        except Exception:
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            continue
        base = _validate_pack(pack, tid)
        if base is None:
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
            warnings.append(f"pack {tid}: invalid pack data")
            continue
        try:
            listed, reason = conformance.pack_status(pack)
        except Exception:
            listed, reason = False, "unreadable conformance data"
        if not listed:
            rows.append(_null_row(tid, "unlisted", "no_receipt", "obtain passing conformance"))
            warnings.append(f"pack {tid}: unlisted: {_sanitize_unlisted(reason)}")
            continue
        try:
            platform_path, _ = load_target_platform(tid, targets_dir=root)
            loaded = load_profiles(base, platform_path, []) if base.get("profiles") else {}
            pids: list[Any] = list(base.get("profiles") or [None])
            built = []
            for pid in pids:
                eff = (effective_platform(base, pid, platform_path=platform_path, profiles=loaded)
                       if pid is not None else base)
                caps = _caps(tid, eff, warnings)
                arts = eff.get("artifacts") if isinstance(eff.get("artifacts"), list) else []
                built.append(_row(tid, pid, "ineligible" if first_rom(arts) is None else "listed",
                                  "no_rom" if first_rom(arts) is None else "static_only",
                                  "use non-ROM workflow" if first_rom(arts) is None else "review feature and control choices", caps))
            rows.extend(built)
        except Exception:
            rows.append(_null_row(tid, "invalid", "bad_pack", "repair data"))
    return rows, warnings
