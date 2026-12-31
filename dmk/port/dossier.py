"""Owned-source dossier validation and source-record mapping."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from dmk.port.jsonio import JsonError, load_json_file


_VALIDATOR = None


def _uniq(vals) -> bool:
    vals = list(vals)
    return len(set(vals)) == len(vals)


def _semantics(doc: dict) -> bool:
    if not isinstance(doc, dict):
        return False
    behaviors, inp, state = doc.get("behaviors"), doc.get("input"), doc.get("state")
    if not all(isinstance(x, list) and x for x in (behaviors, inp, state)):
        return False
    if not any(b.get("requirement") == "core" for b in behaviors):
        return False
    bids = {b["id"] for b in behaviors}
    if len(bids) != len(behaviors):
        return False
    sids = {s["id"] for s in state}
    if len(sids) != len(state):
        return False
    media = doc.get("media") or {}
    assets = media.get("assets", [])
    cues = media.get("cues", [])
    if len({a["id"] for a in assets}) != len(assets):
        return False
    if len(set(cues)) != len(cues):
        return False
    if any(i.get("feature") not in bids for i in inp):
        return False
    if len({(i["context"], i["action"], i["edge"]) for i in inp}) != len(inp):
        return False
    if len({(i["context"], i["control"], i["edge"]) for i in inp}) != len(inp):
        return False
    pers = media.get("persistence") or {}
    fields = pers.get("fields", [])
    if pers.get("mode") == "persistent":
        if not fields or len(set(fields)) != len(fields):
            return False
        if any(f not in sids for f in fields):
            return False
    elif pers.get("mode") == "volatile":
        if fields:
            return False
    if doc["source"].get("rights") == "redistributable" and any(
            a.get("rights") == "private-test" for a in assets):
        return False
    return True


def _has_float(v) -> bool:
    if isinstance(v, float):
        return True
    if isinstance(v, list):
        return any(_has_float(x) for x in v)
    if isinstance(v, dict):
        return any(_has_float(k) or _has_float(x) for k, x in v.items())
    return False


def _schema_ok(doc) -> bool:
    global _VALIDATOR
    try:
        if _VALIDATOR is None:
            import jsonschema
            from dmk.validator import load_schema
            schema = load_schema("port-source")
            _VALIDATOR = jsonschema.Draft202012Validator(schema)
        for _err in _VALIDATOR.iter_errors(doc):
            return False
        return True
    except Exception:
        return False


def load_dossier(src: Path) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    """Return (source record|None, errors, warnings); exit-2 errors only."""
    try:
        doc = load_json_file(src, "SRC")
    except JsonError as exc:
        return None, [str(exc)], []
    if not isinstance(doc, dict):
        return None, ["SRC: invalid dossier"], []
    if _has_float(doc):
        return None, ["SRC: invalid dossier"], []
    if not _schema_ok(doc):
        return None, ["SRC: invalid dossier"], []
    if not _semantics(doc):
        return None, ["SRC: invalid dossier"], []
    src_doc = doc["source"]
    record = {
        "form": "external-dossier",
        "id": src_doc["id"], "revision": src_doc["revision"],
        "machine": src_doc["machine"], "profiles": [],
        "rights": src_doc["rights"],
        "features": [{"id": b["id"], "definition": b, "disposition": None}
                     for b in sorted(doc["behaviors"], key=lambda b: b["id"])],
        "controls": doc["input"],
        "details": {"source": src_doc, "state": doc["state"], "media": doc["media"]},
    }
    return record, [], []
