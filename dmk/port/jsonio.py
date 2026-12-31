"""Shared strict JSON loader for `dmk port` (PR 3 reuses it unchanged)."""
from __future__ import annotations

import json
import math
import os
import stat
from decimal import Decimal, InvalidOperation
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


def _parse_float(text):
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError("bad number") from None


def _normalize(v):
    """Convert Decimal floats exactly; reject non-finite/unsupported values."""
    if v is None or isinstance(v, (str, bool)):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, Decimal):
        if not v.is_finite():
            raise ValueError("non-finite number")
        if v == v.to_integral_value():
            return int(v)
        return float(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ValueError("non-finite number")
        return v
    if isinstance(v, list):
        return [_normalize(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _normalize(x) for k, x in v.items()}
    raise ValueError("unsupported value")


def load_json_file(path: Path, label: str = "SRC") -> Any:
    """Load a regular JSON file via a single O_NOFOLLOW descriptor.

    lstat distinguishes broken symlinks; the fd is then fstat-checked and
    read with a hard cap, so a swap between check and read cannot redirect
    the read through a symlink or special file, and growth past the cap is
    rejected without unbounded buffering.
    """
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
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        raise JsonError(f"{label}: unreadable") from None
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            raise JsonError(f"{label}: not a regular file")
        if fst.st_size > MAX_BYTES:
            raise JsonError(f"{label}: too large")
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, min(65536, MAX_BYTES + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise JsonError(f"{label}: too large")
            chunks.append(chunk)
        raw = b"".join(chunks)
    except JsonError:
        raise
    except OSError:
        raise JsonError(f"{label}: unreadable") from None
    finally:
        os.close(fd)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise JsonError(f"{label}: invalid UTF-8") from None
    try:
        doc = json.loads(text, object_pairs_hook=_no_dup,
                         parse_constant=_reject_constant, parse_float=_parse_float)
        return _normalize(doc)
    except JsonError:
        raise
    except Exception:
        raise JsonError(f"{label}: invalid JSON") from None
