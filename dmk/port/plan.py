"""Directional comparison and worklist for `dmk port plan` (read-only)."""
from __future__ import annotations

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


def _controls_equal(a: Any, b: Any) -> bool:
    return a == b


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
        a, b = src.get("definition"), tgt.get("definition")
        relation = "shared" if a == b else "changed"
    review: list[str] = []
    if relation != "shared":
        review.append("definition")
    if src is not None and tgt is not None and src.get("disposition") != tgt.get("disposition"):
        review.append("decision")
    src_core, tgt_core = _is_core(src), _is_core(tgt)
    if (src_core and (tgt is None or _dropped(tgt))) or (tgt_core and (src is None or _dropped(src))):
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
        out = []
        for fid in sorted(src):
            item = _item(fid, src[fid], None, controls_equal=False)
            item["relation"] = "unmapped"
            item["review"] = list(_UNMAPPED_REVIEW)
            out.append(item)
        return out
    tgt = _by_id(comparison)
    controls_equal = _controls_equal(source.get("controls", []), comparison.get("controls", []))
    return [_item(fid, src.get(fid), tgt.get(fid), controls_equal)
            for fid in sorted(set(src) | set(tgt))]


def next_action(work: list[dict]) -> str:
    for item in work:
        if item["review"]:
            return f"review {item['id']}: {item['review'][0]}"
    return "no structural differences"


def load_comparisons(paths: list[tuple[str, Path]], source_id: Any, root: Path,
                     requested: list[str]) -> dict[tuple[str, Any], dict]:
    """Validate each explicit `--against` showcase before joining.

    Returns a map keyed by (target_id, profile). Raises ComparisonError.
    """
    found: dict[tuple[str, Any], dict] = {}
    for label, path in paths:
        record, errors, _warnings = inventory.load_source(path, root)
        if errors or not isinstance(record, dict):
            raise ComparisonError(f"{label}: invalid showcase")
        if record.get("id") != source_id:
            raise ComparisonError(f"{label}: source id mismatch")
        machine = record.get("machine")
        if machine not in requested:
            raise ComparisonError(f"{label}: target not requested")
        for profile in record.get("profiles", [None]):
            key = (machine, profile)
            if key in found:
                raise ComparisonError(f"{label}: duplicate comparison")
            found[key] = record
    return found


def build_plan(rows: list[dict], source: dict, comparisons: dict[tuple[str, Any], dict],
               warnings: list[str]) -> tuple[list[dict], bool]:
    """Attach `comparison` and `work` to inspect rows; return (rows, ok)."""
    any_review = False
    for row in rows:
        row["comparison"] = None
        row["work"] = []
        key = (row["id"], row["profile"])
        if row["status"] != "listed":
            any_review = True
            if key in comparisons:
                warnings.append(f"comparison for {row['id']} could not be used: {row['status']}")
            continue
        comp = comparisons.get(key)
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
