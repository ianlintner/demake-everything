"""Showcase source loading for `dmk port inspect` (read-only)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml

from dmk.paths import confined_tree
from dmk.rules.profiles import effective_platform, selected_profiles
from dmk.validator import (load_showcase_ir, load_target_platform,
                           validate_demake)


def load_source(src: Path, root: Path) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    """Validate and load a showcase; return (record|None, errors, warnings)."""
    try:
        confined_tree(src)
    except (ValueError, OSError) as exc:
        return None, [f"source: {exc}"], []
    result = validate_demake(src, targets_dir=root)
    if not result.ok:
        return None, list(result.errors), list(result.warnings)
    warnings: list[str] = []
    try:
        source_doc, plan, _platform = load_showcase_ir(src, targets_dir=root, warnings=warnings)
        _, base = load_target_platform(plan["target_id"], targets_dir=root, warnings=warnings)
    except (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as exc:
        return None, [f"source: {exc}"], warnings
    try:
        selected: list[str | None] = (list(selected_profiles(plan, base))
                                      if base.get("profiles") else [None])
    except ValueError as exc:
        return None, [f"source: {exc}"], warnings
    features = source_doc.get("features", [])
    dispositions = plan.get("dispositions", [])
    if not isinstance(features, list) or not isinstance(dispositions, list):
        return None, ["source: features and dispositions must be lists"], warnings
    if len({f.get("id") for f in features if isinstance(f, dict)}) != len(features):
        return None, ["source: duplicate feature id"], warnings
    if any(not isinstance(f, dict) or "id" not in f for f in features):
        return None, ["source: feature missing id"], warnings
    if len({d.get("feature_id") for d in dispositions if isinstance(d, dict)}) != len(dispositions):
        return None, ["source: duplicate disposition id"], warnings
    if any(not isinstance(d, dict) or "feature_id" not in d for d in dispositions):
        return None, ["source: disposition missing feature_id"], warnings
    feat_ids = {f["id"] for f in features}
    disp_ids = {d["feature_id"] for d in dispositions}
    if feat_ids != disp_ids:
        return None, ["source: disposition ids do not match feature ids"], warnings
    # Validate effective platforms for selected profiles (source sanity).
    try:
        _, platform_path = load_target_platform(plan["target_id"], targets_dir=root)
        for pid in selected:
            if pid is not None:
                effective_platform(base, pid, platform_path=platform_path)
    except (FileNotFoundError, ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as exc:
        return None, [f"source: {exc}"], warnings
    try:
        revision = hashlib.sha256(
            (src / "source-spec.yaml").read_bytes() + b"\x00"
            + (src / "demake-plan.yaml").read_bytes()).hexdigest()
    except OSError as exc:
        return None, [f"source: {exc}"], warnings
    by_disp = {d["feature_id"]: d for d in dispositions}
    record = {
        "form": "showcase",
        "id": source_doc.get("id"),
        "revision": revision,
        "machine": plan.get("target_id"),
        "profiles": selected,
        "rights": "unverified",
        "features": [{"id": f["id"], "definition": f, "disposition": by_disp[f["id"]]}
                     for f in sorted(features, key=lambda f: f["id"])],
        "controls": plan.get("controls", []),
        "details": {},
    }
    return record, [], warnings
