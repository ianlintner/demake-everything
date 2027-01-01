"""Strict validator for a prior `port-report/1` plan report."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from dmk.port.jsonio import JsonError, load_json_file

_TOP = {"version", "operation", "ok", "source", "rows", "errors", "warnings", "changes"}
_SOURCE = {"form", "id", "revision", "machine", "profiles", "rights", "features",
           "controls", "details"}
_FEATURE = {"id", "definition", "disposition"}
_ROW = {"id", "profile", "status", "reason", "next", "capabilities", "sdk", "build",
        "gameplay", "work", "comparison"}
_ITEM = {"id", "relation", "from", "to", "review"}
_COMP = {"revision", "controls"}
_REVIEW = ["definition", "decision", "core_drop", "controls"]
_RELATIONS = ("shared", "changed", "source_only", "target_only", "unmapped")
_STATUS = {"listed": "static_only", "missing": "no_pack", "invalid": "bad_pack",
           "unlisted": "no_receipt", "ineligible": "no_rom"}
_TOKEN = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")
_FEATURE_ID = re.compile(r"\A[a-z0-9_-]+\Z")
_UNMEASURED = "not_measured"


class PriorError(Exception):
    """Sanitized prior-report error (exit 2)."""


def _fail(label: str) -> PriorError:
    return PriorError(f"{label}: invalid prior report")


def _is_plain(v: Any) -> bool:
    if v is None or isinstance(v, (str, bool, int)):
        return True
    if isinstance(v, float):
        return v == v and v not in (float("inf"), float("-inf"))
    if isinstance(v, list):
        return all(_is_plain(x) for x in v)
    if isinstance(v, dict):
        return all(isinstance(k, str) and _is_plain(x) for k, x in v.items())
    return False


def _str_or_none(v: Any) -> bool:
    return v is None or isinstance(v, str)


def _check_feature(rec: Any, fid: str) -> None:
    if rec is None:
        return
    if not isinstance(rec, dict) or set(rec) != _FEATURE:
        raise _fail("work")
    if rec["id"] != fid or not isinstance(rec["definition"], dict):
        raise _fail("work")
    if rec["definition"].get("id") != fid:
        raise _fail("work")
    if rec["disposition"] is not None and not isinstance(rec["disposition"], dict):
        raise _fail("work")


def _check_work(items: Any) -> None:
    if not isinstance(items, list):
        raise _fail("work")
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != _ITEM:
            raise _fail("work")
        fid = item["id"]
        if not isinstance(fid, str) or not _FEATURE_ID.match(fid) or fid in seen:
            raise _fail("work")
        seen.add(fid)
        if item["relation"] not in _RELATIONS:
            raise _fail("work")
        _check_feature(item["from"], fid)
        _check_feature(item["to"], fid)
        for side in ("from", "to"):
            rec = item[side]
            if rec is not None and isinstance(rec["disposition"], dict) \
                    and rec["disposition"].get("feature_id") != fid:
                raise _fail("work")
        review = item["review"]
        if not isinstance(review, list) or any(not isinstance(r, str) for r in review):
            raise _fail("work")
        if review != [r for r in _REVIEW if r in review] or len(set(review)) != len(review):
            raise _fail("work")
        rel = item["relation"]
        if rel == "shared":
            if item["review"] and "definition" in item["review"]:
                raise _fail("work")
            if item["from"] is None or item["to"] is None:
                raise _fail("work")
            if item["from"]["definition"] != item["to"]["definition"]:
                raise _fail("work")
        elif rel == "changed":
            if item["from"] is None or item["to"] is None:
                raise _fail("work")
            if item["from"]["definition"] == item["to"]["definition"]:
                raise _fail("work")
            if "definition" not in review:
                raise _fail("work")
        elif rel == "source_only":
            if item["from"] is None or item["to"] is not None or "definition" not in review:
                raise _fail("work")
        elif rel == "target_only":
            if item["to"] is None or item["from"] is not None or "definition" not in review:
                raise _fail("work")
        elif rel == "unmapped":
            if item["from"] is None or item["to"] is not None:
                raise _fail("work")
            if review != ["definition", "decision", "controls"]:
                raise _fail("work")


def _check_row(row: Any) -> None:
    if not isinstance(row, dict) or set(row) != _ROW:
        raise _fail("rows")
    if not isinstance(row["id"], str) or not _TOKEN.match(row["id"]):
        raise _fail("rows")
    if not _str_or_none(row["profile"]) or not isinstance(row["next"], str):
        raise _fail("rows")
    status = row["status"]
    if status not in _STATUS or row["reason"] != _STATUS[status]:
        raise _fail("rows")
    if (row["sdk"], row["build"], row["gameplay"]) != (_UNMEASURED,) * 3:
        raise _fail("rows")
    caps = row["capabilities"]
    if caps is not None and not isinstance(caps, dict):
        raise _fail("rows")
    if status != "listed":
        if row["work"] != [] or row["comparison"] is not None or caps is not None:
            raise _fail("rows")
        if row["profile"] is not None:
            raise _fail("rows")
        return
    if not isinstance(caps, dict):
        raise _fail("rows")
    if not _is_plain(caps):
        raise _fail("rows")
    comp = row["comparison"]
    if comp is not None:
        if not isinstance(comp, dict) or set(comp) != _COMP:
            raise _fail("rows")
        if not isinstance(comp["revision"], str) or not isinstance(comp["controls"], list):
            raise _fail("rows")
    work = row["work"]
    _check_work(work)
    if not work:
        raise _fail("rows")
    if comp is None and any(i["relation"] != "unmapped" for i in work):
        raise _fail("rows")
    if comp is not None and any(i["relation"] == "unmapped" for i in work):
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
    if not isinstance(doc["changes"], list):
        raise _fail(label)
    if doc["errors"]:
        raise _fail(label)
    if not _is_plain(doc):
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
    if prior_source["id"] != source.get("id") or prior_source["form"] != source.get("form") \
            or prior_source["machine"] != source.get("machine") \
            or prior_source["profiles"] != source.get("profiles"):
        raise _fail(label)
    seen: set[tuple] = set()
    for row in doc["rows"]:
        _check_row(row)
        key = (row["id"], row["profile"])
        if key in seen:
            raise _fail(label)
        seen.add(key)
    return doc
