"""Shared strict JSON loader for `dmk port` (PR 3 reuses it unchanged)."""
from __future__ import annotations

import json
import math
import os
import stat
from pathlib import Path
from typing import Any

MAX_BYTES = 2 * 1024 * 1024


class JsonError(Exception):
    """Sanitized loader error; message uses only the caller's label."""


def _no_dup(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("duplicate key")
        obj[k] = v
    return obj


def _reject_constant(value):
    raise ValueError(f"non-finite {value}")


def _check_plain(v):
    if v is None or isinstance(v, (str, bool)):
        return
    if isinstance(v, int):
        return
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ValueError("non-finite number")
        return
    if isinstance(v, list):
        for x in v: _check_plain(x)
        return
    if isinstance(v, dict):
        for k, x in v.items():
            if not isinstance(k, str): raise ValueError("non-string key")
            _check_plain(x)
        return
    raise ValueError("unsupported value")


def load_json_file(path: Path, label: str = "SRC") -> Any:
    """Load a regular JSON file, rejecting symlinks before any resolution."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise JsonError(f"{label}: missing") from None
    except OSError:
        raise JsonError(f"{label}: unreadable") from None
    if stat.S_ISLNK(st.st_mode):
        raise JsonError(f"{label}: symlink" + ("" if path.exists() else " (broken)"))
    if not stat.S_ISREG(st.st_mode):
        raise JsonError(f"{label}: not a regular file")
    if st.st_size > MAX_BYTES:
        raise JsonError(f"{label}: too large")
    try:
        raw = path.read_bytes()
    except OSError:
        raise JsonError(f"{label}: unreadable") from None
    if len(raw) > MAX_BYTES:
        raise JsonError(f"{label}: too large")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise JsonError(f"{label}: invalid UTF-8") from None
    try:
        doc = json.loads(text, object_pairs_hook=_no_dup, parse_constant=_reject_constant)
    except Exception:
        raise JsonError(f"{label}: invalid JSON") from None
    try:
        _check_plain(doc)
    except ValueError:
        raise JsonError(f"{label}: non-finite number") from None
    return doc
