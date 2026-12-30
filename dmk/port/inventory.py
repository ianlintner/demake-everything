"""Showcase source loading for `dmk port inspect` (read-only)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

import yaml

from dmk.paths import confined_tree
from dmk.rules.profiles import effective_platform, selected_profiles
from dmk.validator import (load_showcase_ir, load_target_platform,
                           load_yaml, validate_demake)

_TOKEN = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")
_EXC = (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError)


def _bad(warnings):
    return None, ["source: invalid showcase"], warnings


def load_source(src: Path, root: Path) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    """Validate and load a showcase; return (record|None, errors, warnings)."""
    try:
        confined_tree(src)
    except _EXC:
        return _bad([])
    # Pre-check the raw plan target before any loader follows it as a path.
    try:
        raw_plan = load_yaml(src / "demake-plan.yaml")
        if not isinstance(raw_plan.get("target_id"), str) or not _TOKEN.match(raw_plan["target_id"]):
            return _bad([])
    except _EXC:
        return _bad([])
    try:
        result = validate_demake(src, targets_dir=root)
    except Exception:
        return _bad([])
    if not result.ok:
        return None, ["source: invalid showcase"], list(result.warnings)
    warnings: list[str] = list(result.warnings)
    try:
        source_doc, plan, _platform = load_showcase_ir(src, targets_dir=root, warnings=warnings)
        platform_path, base = load_target_platform(plan["target_id"], targets_dir=root)
    except _EXC:
        return _bad(warnings)
    if not isinstance(plan.get("target_id"), str) or not _TOKEN.match(str(plan["target_id"])):
        return _bad(warnings)
    try:
        selected = list(selected_profiles(plan, base)) if base.get("profiles") else [None]
    except Exception:
        return _bad(warnings)
    features, dispositions = source_doc.get("features"), plan.get("dispositions")
    if not isinstance(features, list) or not isinstance(dispositions, list):
        return _bad(warnings)
    if any(not isinstance(f, dict) or not isinstance(f.get("id"), str) for f in features):
        return _bad(warnings)
    if any(not isinstance(d, dict) or not isinstance(d.get("feature_id"), str) for d in dispositions):
        return _bad(warnings)
    if len({f["id"] for f in features}) != len(features):
        return _bad(warnings)
    if len({d["feature_id"] for d in dispositions}) != len(dispositions):
        return _bad(warnings)
    if {f["id"] for f in features} != {d["feature_id"] for d in dispositions}:
        return _bad(warnings)
    try:
        for pid in selected:
            if pid is not None:
                effective_platform(base, pid, platform_path=platform_path)
    except _EXC:
        return _bad(warnings)
    try:
        revision = hashlib.sha256(
            (src / "source-spec.yaml").read_bytes() + b"\x00"
            + (src / "demake-plan.yaml").read_bytes()).hexdigest()
    except OSError:
        return _bad(warnings)
    by_disp = {d["feature_id"]: d for d in dispositions}
    record = {
        "form": "showcase", "id": source_doc.get("id"), "revision": revision,
        "machine": plan["target_id"], "profiles": selected, "rights": "unverified",
        "features": [{"id": f["id"], "definition": f, "disposition": by_disp[f["id"]]}
                     for f in sorted(features, key=lambda f: f["id"])],
        "controls": plan.get("controls", []), "details": {},
    }
    return record, [], warnings
