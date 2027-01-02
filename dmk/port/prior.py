"""Strict validator for a prior `port-report/1` plan report."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from dmk.port.jsonio import JsonError, load_json_file
from dmk.port.plan import json_equal

_TOP = {"version", "operation", "ok", "source", "rows", "errors", "warnings", "changes"}
_SOURCE = {"form", "id", "revision", "machine", "profiles", "rights", "features",
           "controls", "details"}
_FEATURE = {"id", "definition", "disposition"}
_ROW = {"id", "profile", "status", "reason", "next", "capabilities", "sdk", "build",
        "gameplay", "work", "comparison"}
_ITEM = {"id", "relation", "from", "to", "review"}
_COMP = {"revision", "controls"}
_CAPS = {"display", "input", "artifacts", "capabilities", "art_format", "player"}
_REVIEW = ["definition", "decision", "core_drop", "controls"]
_RELATIONS = ("shared", "changed", "source_only", "target_only", "unmapped")
_STATUS = {"listed": "static_only", "missing": "no_pack", "invalid": "bad_pack",
           "unlisted": "no_receipt", "ineligible": "no_rom"}
_NEXT = {"listed": "review feature and control choices", "missing": "author and qualify a pack",
         "invalid": "repair data", "unlisted": "obtain passing conformance",
         "ineligible": "use non-ROM workflow"}
_TOKEN = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")
_HI_FEATURE_ID = re.compile(r"\A[a-z0-9_-]+\Z")
_UNMEASURED = "not_measured"


class PriorError(Exception):
    """Sanitized prior-report error (exit 2)."""


def _fail(label: str) -> PriorError:
    return PriorError(f"{label}: invalid prior report")


def _is_plain(v: Any) -> bool:
    stack = [v]
    while stack:
        item = stack.pop()
        if item is None or isinstance(item, (str, bool, int)):
            continue
        if isinstance(item, float):
            if not math.isfinite(item):
                return False
            continue
        if isinstance(item, list):
            stack.extend(item)
            continue
        if isinstance(item, dict):
            for k, x in item.items():
                if not isinstance(k, str):
                    return False
                stack.append(x)
            continue
        return False
    return True


def _token(v: Any) -> bool:
    return isinstance(v, str) and bool(_TOKEN.match(v))


def _check_profile(v: Any) -> None:
    if v is not None and not _token(v):
        raise _fail("rows")


def _check_feature(rec: Any, fid: str) -> None:
    if rec is None:
        return
    if not isinstance(rec, dict) or set(rec) != _FEATURE or rec["id"] != fid:
        raise _fail("work")
    definition = rec["definition"]
    if not isinstance(definition, dict) or definition.get("id") != fid \
            or not isinstance(definition.get("priority", definition.get("requirement")), str):
        raise _fail("work")
    disp = rec["disposition"]
    if disp is not None:
        if not isinstance(disp, dict) or disp.get("feature_id") != fid \
                or not isinstance(disp.get("action"), str) or not disp["action"] \
                or not isinstance(disp.get("rationale"), str) or not disp["rationale"]:
            raise _fail("work")
        if disp.get("era_replacement") is not None and not isinstance(disp["era_replacement"], str):
            raise _fail("work")


def _check_review(item: dict, source: dict, comp: dict | None) -> None:
    review = item["review"]
    if not isinstance(review, list) or any(not isinstance(r, str) for r in review):
        raise _fail("work")
    if len(set(review)) != len(review) or review != [r for r in _REVIEW if r in review]:
        raise _fail("work")
    rel, frm, to = item["relation"], item["from"], item["to"]
    if rel == "unmapped":
        if frm is None or to is not None or review != ["definition", "decision", "controls"]:
            raise _fail("work")
        return
    if rel in ("source_only", "target_only"):
        if (frm is None) == (rel == "source_only") or (to is None) == (rel == "target_only") \
                or "definition" not in review or "decision" not in review:
            raise _fail("work")
        from dmk.port.plan import _core_drop
        if ("core_drop" in review) != _core_drop(frm, to):
            raise _fail("work")
        _check_controls(review, source, comp)
        return
    if frm is None or to is None:
        raise _fail("work")
    if (rel == "shared") != json_equal(frm["definition"], to["definition"]):
        raise _fail("work")
    if ("definition" in review) == (rel == "shared"):
        raise _fail("work")
    if ("decision" in review) == json_equal(frm["disposition"], to["disposition"]):
        raise _fail("work")
    from dmk.port.plan import _core_drop
    if ("core_drop" in review) != _core_drop(frm, to):
        raise _fail("work")
    _check_controls(review, source, comp)


def _check_controls(review: list, source: dict, comp: dict | None) -> None:
    if comp is not None and ("controls" in review) == json_equal(
            source.get("controls"), comp.get("controls")):
        raise _fail("work")


def _check_work(items: Any, source: dict, comp: dict | None) -> dict[str, dict]:
    if not isinstance(items, list):
        raise _fail("work")
    seen: dict[str, dict] = {}
    for item in items:
        if not isinstance(item, dict) or set(item) != _ITEM:
            raise _fail("work")
        fid = item["id"]
        if not isinstance(fid, str) or not _HI_FEATURE_ID.match(fid) or fid in seen:
            raise _fail("work")
        if item["relation"] not in _RELATIONS:
            raise _fail("work")
        _check_feature(item["from"], fid)
        _check_feature(item["to"], fid)
        _check_review(item, source, comp)
        seen[fid] = item
    return seen


def _check_caps(caps: Any) -> None:
    if not isinstance(caps, dict):
        raise _fail("rows")


def _check_row(row: Any, prior_source: dict) -> None:
    if not isinstance(row, dict) or set(row) != _ROW:
        raise _fail("rows")
    if not _token(row["id"]):
        raise _fail("rows")
    _check_profile(row["profile"])
    status = row["status"]
    if not isinstance(status, str) or status not in _STATUS or row["reason"] != _STATUS[status]:
        raise _fail("rows")
    if (row["sdk"], row["build"], row["gameplay"]) != (_UNMEASURED,) * 3:
        raise _fail("rows")
    if status != "listed" and row["next"] != _NEXT[status]:
        raise _fail("rows")
    caps = row["capabilities"]
    if caps is not None:
        _check_caps(caps)
    if status in ("listed", "ineligible"):
        if caps is None:
            raise _fail("rows")
    elif caps is not None or row["profile"] is not None:
        raise _fail("rows")
    comp = row["comparison"]
    if comp is not None:
        if not isinstance(comp, dict) or set(comp) != _COMP:
            raise _fail("rows")
        if not isinstance(comp["revision"], str) or not isinstance(comp["controls"], list):
            raise _fail("rows")
    work = row["work"]
    if status != "listed":
        if work != [] or comp is not None:
            raise _fail("rows")
        return
    items = _check_work(work, prior_source, comp)
    if not items:
        raise _fail("rows")
    src_ids = {f["id"]: f for f in prior_source["features"]}
    if comp is None:
        if any(i["relation"] != "unmapped" for i in items.values()):
            raise _fail("rows")
        if set(items) != set(src_ids):
            raise _fail("rows")
    else:
        if any(i["relation"] == "unmapped" for i in items.values()):
            raise _fail("rows")
        for fid, item in items.items():
            frm = item["from"]
            if frm is not None:
                if fid not in src_ids:
                    raise _fail("work")
                if not json_equal(frm["definition"], src_ids[fid]["definition"]):
                    raise _fail("work")
        if not set(src_ids) <= set(items) or any(
                items[fid]["from"] is None for fid in src_ids if fid in items):
            raise _fail("work")
    if not isinstance(row["next"], str):
        raise _fail("rows")


def validate_prior(path: Path, source: dict, label: str = "PRIOR") -> dict:
    """Load and validate a prior plan report for `source`; return it."""
    try:
        doc = load_json_file(path, label)
    except JsonError as exc:
        raise PriorError(str(exc)) from None
    if not isinstance(doc, dict) or set(doc) != _TOP:
        raise _fail(label)
    if doc["version"] != "port-report/1" or doc["operation"] != "plan":
        raise _fail(label)
    if not isinstance(doc["ok"], bool):
        raise _fail(label)
    for key in ("errors", "warnings"):
        if not isinstance(doc[key], list) or any(not isinstance(x, str) for x in doc[key]):
            raise _fail(label)
    if not isinstance(doc["changes"], list) or doc["errors"]:
        raise _fail(label)
    if not isinstance(doc["rows"], list) or not doc["rows"]:
        raise _fail(label)
    prior_source = doc["source"]
    if not isinstance(prior_source, dict) or set(prior_source) != _SOURCE:
        raise _fail(label)
    for key in ("form", "id", "revision", "machine", "rights"):
        if not isinstance(prior_source[key], str):
            raise _fail(label)
    if not isinstance(prior_source["features"], list) or not isinstance(prior_source["controls"], list) \
            or not isinstance(prior_source["details"], dict) \
            or not isinstance(prior_source["profiles"], list):
        raise _fail(label)
    profiles = prior_source["profiles"]
    if any(p is not None and not _token(p) for p in profiles) \
            or len(set(profiles)) != len(profiles):
        raise _fail(label)
    if not _is_plain(doc):
        raise _fail(label)
    if prior_source["id"] != source.get("id") or prior_source["form"] != source.get("form") \
            or prior_source["machine"] != source.get("machine") \
            or profiles != source.get("profiles"):
        raise _fail(label)
    feats: set[str] = set()
    for f in prior_source["features"]:
        if not isinstance(f, dict) or set(f) != _FEATURE:
            raise _fail(label)
        fid = f["id"]
        if not isinstance(fid, str) or not _HI_FEATURE_ID.match(fid) or fid in feats:
            raise _fail(label)
        feats.add(fid)
        _check_feature(f, fid)
    seen: set[tuple[str, Any]] = set()
    for row in doc["rows"]:
        _check_row(row, prior_source)
        key = (row["id"], row["profile"])
        if key in seen:
            raise _fail(label)
        seen.add(key)
    any_review = any(r["status"] != "listed" or any(w["review"] for w in r["work"])
                     for r in doc["rows"])
    if doc["ok"] != (not any_review):
        raise _fail(label)
    return doc
