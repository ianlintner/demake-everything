"""Directional comparison and worklist for `dmk port plan` (read-only)."""
from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any

from dmk.port import inventory

_CORE = "core"
_UNMAPPED_REVIEW = ["definition", "decision", "controls"]


class ComparisonError(Exception):
    """Sanitized explicit `--against` error (exit 2)."""


def _is_core(record: dict | None) -> bool:
    if not isinstance(record, dict):
        return False
    definition = record.get("definition")
    if not isinstance(definition, dict):
        return False
    return definition.get("priority") == _CORE or definition.get("requirement") == _CORE


def _dropped(record: dict | None) -> bool:
    if not isinstance(record, dict):
        return False
    disp = record.get("disposition")
    return isinstance(disp, dict) and disp.get("action") == "drop"


def json_equal(a: Any, b: Any) -> bool:
    """Deep JSON equality that distinguishes booleans from numbers."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return len(a) == len(b) and all(k in b and json_equal(v, b[k]) for k, v in a.items())
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def _core_drop(src: dict | None, tgt: dict | None) -> bool:
    for rec, other in ((src, tgt), (tgt, src)):
        if _is_core(rec) and (other is None or _dropped(other) or _dropped(rec)):
            return True
    return False


def _item(fid: str, src: dict | None, tgt: dict | None, controls_equal: bool) -> dict:
    frm = _record(src)
    to = _record(tgt)
    if src is None and tgt is None:
        raise ValueError("empty item")
    if src is None:
        relation = "target_only"
    elif tgt is None:
        relation = "source_only"
    else:
        relation = "shared" if json_equal(src.get("definition"), tgt.get("definition")) else "changed"
    review: list[str] = []
    if relation != "shared":
        review.append("definition")
    if src is None or tgt is None or not json_equal(src.get("disposition"), tgt.get("disposition")):
        review.append("decision")
    if _core_drop(src, tgt):
        review.append("core_drop")
    if not controls_equal:
        review.append("controls")
    return {"id": fid, "relation": relation, "from": frm, "to": to, "review": review}


def _record(rec: dict | None) -> dict | None:
    if rec is None:
        return None
    return {"id": rec["id"], "definition": rec.get("definition"),
            "disposition": rec.get("disposition")}


def _by_id(source: dict) -> dict[str, dict]:
    return {f["id"]: f for f in source.get("features", [])}


def work_for(source: dict, comparison: dict | None) -> list[dict]:
    """Build sorted work items for one listed plan row."""
    src = _by_id(source)
    if comparison is None:
        return [_item(fid, src[fid], None, controls_equal=False) | {
            "relation": "unmapped", "review": list(_UNMAPPED_REVIEW)} for fid in sorted(src)]
    tgt = _by_id(comparison)
    controls_equal = json_equal(source.get("controls", []), comparison.get("controls", []))
    return [_item(fid, src.get(fid), tgt.get(fid), controls_equal)
            for fid in sorted(set(src) | set(tgt))]


def next_action(work: list[dict]) -> str:
    for item in work:
        if item["review"]:
            return f"review {item['id']}: {item['review'][0]}"
    return "no structural differences"


def _check_tree(path: Path, label: str) -> None:
    """Bound every child of a comparison bundle: regular files only, no links."""
    try:
        real = path.resolve()
    except (RuntimeError, OSError):
        raise ComparisonError(f"{label}: path invalid") from None

    def _bad(exc: OSError) -> None:
        raise exc

    try:
        for folder, dirs, files in os.walk(real, onerror=_bad):
            for name in (*dirs, *files):
                child = Path(folder, name)
                try:
                    st = os.lstat(child)
                except OSError:
                    raise ComparisonError(f"{label}: invalid showcase") from None
                if stat.S_ISLNK(st.st_mode):
                    raise ComparisonError(f"{label}: invalid showcase")
                if not stat.S_ISDIR(st.st_mode) and not stat.S_ISREG(st.st_mode):
                    raise ComparisonError(f"{label}: invalid showcase")
    except ComparisonError:
        raise
    except OSError:
        raise ComparisonError(f"{label}: invalid showcase") from None


def _pack_valid(root: Path, tid: str) -> bool:
    pack = root / tid
    try:
        if pack.is_symlink() or not pack.is_dir():
            return False
        platform = pack / "platform.yaml"
        if platform.is_symlink() or not platform.is_file():
            return False
        # Structural pack validity only: a pack that is valid but unlisted
        # (no conformance receipt) or ineligible still yields a usable
        # comparison record; build_plan warns when it cannot be joined.
        from dmk.port.targets import _validate_pack
        return _validate_pack(pack, tid) is not None
    except Exception:
        return False


def load_comparisons(paths: list[tuple[str, Path]], source_id: Any, root: Path,
                     requested: list[str]) -> tuple[dict[tuple[str, Any], dict], list[str]]:
    """Validate each explicit `--against` showcase before joining.

    Returns a map keyed by (target_id, profile) and preserved warnings.
    Raises ComparisonError for any invalid bundle.
    """
    found: dict[tuple[str, Any], dict] = {}
    warnings: list[str] = []
    for label, path in paths:
        _check_tree(path, label)
        try:
            record, errors, ws = inventory.load_source(path, root)
        except Exception:
            raise ComparisonError(f"{label}: invalid showcase") from None
        if errors or not isinstance(record, dict):
            raise ComparisonError(f"{label}: invalid showcase")
        if record.get("id") != source_id:
            raise ComparisonError(f"{label}: source id mismatch")
        machine = record.get("machine")
        if not isinstance(machine, str) or machine not in requested:
            raise ComparisonError(f"{label}: target not requested")
        if not _pack_valid(root, machine):
            raise ComparisonError(f"{label}: invalid showcase")
        profiles = record.get("profiles")
        if not isinstance(profiles, list) or not profiles:
            profiles = [None]
        if any(p is not None and not isinstance(p, str) for p in profiles):
            raise ComparisonError(f"{label}: invalid showcase")
        for profile in profiles:
            key = (machine, profile)
            if key in found:
                raise ComparisonError(f"{label}: duplicate comparison")
            found[key] = record
        warnings.extend(ws)
    return found, warnings


def build_plan(rows: list[dict], source: dict, comparisons: dict[tuple[str, Any], dict],
               warnings: list[str]) -> tuple[list[dict], bool]:
    """Attach `comparison` and `work` to inspect rows; return (rows, ok)."""
    any_review = False
    for row in rows:
        row["comparison"] = None
        row["work"] = []
        if row["status"] != "listed":
            any_review = True
            keys = [k for k in comparisons if k[0] == row["id"]]
            if keys:
                warnings.append(f"comparison for {row['id']} could not be used: {row['status']}")
            continue
        comp = comparisons.get((row["id"], row["profile"]))
        if comp is None:
            work = work_for(source, None)
        else:
            row["comparison"] = {"revision": comp.get("revision"),
                                 "controls": comp.get("controls", [])}
            work = work_for(source, comp)
        row["work"] = work
        row["next"] = next_action(work)
        if any(item["review"] for item in work):
            any_review = True
    ok = bool(rows) and not any_review
    return rows, ok
