"""Compare a current plan report with a validated prior report (read-only)."""
from __future__ import annotations

from typing import Any

from dmk.port.plan import json_equal

_ROW_SKIP = {"work", "comparison", "next"}
_SOURCE_SKIP = {"features", "revision"}
_DETAIL_SKIP = {("source", "revision")}


def _strip_source(source: dict) -> dict:
    out = {k: v for k, v in source.items() if k not in _SOURCE_SKIP}
    details = dict(source.get("details") or {})
    inner = details.get("source")
    if isinstance(inner, dict):
        details["source"] = {k: v for k, v in inner.items()
                             if ("source", k) not in _DETAIL_SKIP}
    out["details"] = details
    return out


def _row_meta(row: dict) -> dict:
    meta = {k: v for k, v in row.items() if k not in _ROW_SKIP}
    comp = row.get("comparison")
    meta["comparison"] = ({k: v for k, v in comp.items() if k != "revision"}
                          if isinstance(comp, dict) else None)
    return meta


def _changes(current: dict, prior: dict) -> list[dict]:
    out: list[dict] = []

    def emit(rid, profile, feature, kind):
        out.append({"id": rid, "profile": profile, "feature": feature, "kind": kind})

    cur_source, old_source = current.get("source") or {}, prior.get("source") or {}
    cur_rows = {(r["id"], r["profile"]): r for r in current.get("rows", [])}
    old_rows = {(r["id"], r["profile"]): r for r in prior.get("rows", [])}
    source_changed = not json_equal(_strip_source(cur_source), _strip_source(old_source))
    for key in sorted(set(cur_rows) | set(old_rows), key=lambda k: (k[0], k[1] or "")):
        rid, profile = key
        cur, old = cur_rows.get(key), old_rows.get(key)
        if cur is None:
            emit(rid, profile, None, "removed")
            continue
        if old is None:
            emit(rid, profile, None, "added")
            continue
        if source_changed or not json_equal(_row_meta(cur), _row_meta(old)):
            emit(rid, profile, None, "changed")
        cur_work = {w["id"]: w for w in cur.get("work", [])}
        old_work = {w["id"]: w for w in old.get("work", [])}
        for fid in sorted(set(cur_work) | set(old_work)):
            a, b = cur_work.get(fid), old_work.get(fid)
            if a is None:
                emit(rid, profile, fid, "removed")
            elif b is None:
                emit(rid, profile, fid, "added")
            elif not json_equal(a, b):
                emit(rid, profile, fid, "changed")
    out.sort(key=lambda c: (c["id"], c["profile"] or "", c["feature"] or ""))
    return out


def diff_reports(current: dict, prior: dict) -> list[dict]:
    """Return sorted change records; never mutates either input."""
    return _changes(current, prior)
