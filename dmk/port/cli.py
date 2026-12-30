"""`dmk port` CLI: read-only `inspect` for showcase directories."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from dmk import validator as validator_module
from dmk.port import inventory, targets as targets_mod

_TOKEN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_USAGE = ("usage: python3 -m dmk port inspect SRC --to ID[,ID...] "
          "[--targets-dir ROOT] [--json]")


class _UsageError(Exception):
    pass


def _segment(argv: list[str]) -> list[str]:
    out = []
    for tok in argv:
        if tok == "--":
            break
        out.append(tok)
    return out


def _parse(argv: list[str]) -> dict[str, Any]:
    if not argv or argv[0] != "inspect":
        raise _UsageError("port: expected subcommand 'inspect'")
    rest = argv[1:]
    src: str | None = None
    to: str | None = None
    root: str | None = None
    seen: set[str] = set()
    after_dd = False
    i = 0
    while i < len(rest):
        tok = rest[i]
        if not after_dd and tok == "--":
            after_dd = True
        elif not after_dd and tok in ("--to", "--targets-dir", "--json"):
            name = tok[2:]
            if name in seen:
                raise _UsageError(f"repeated flag --{name}")
            seen.add(name)
            if name == "json":
                pass
            else:
                if i + 1 >= len(rest) or rest[i + 1].startswith("--") and name == "to" and False:
                    pass
                if i + 1 >= len(rest):
                    raise _UsageError(f"missing value for --{name}")
                i += 1
                if name == "to":
                    to = rest[i]
                else:
                    root = rest[i]
        elif not after_dd and tok.startswith("--to="):
            if "to" in seen:
                raise _UsageError("repeated flag --to")
            seen.add("to"); to = tok[5:]
        elif not after_dd and tok.startswith("--targets-dir="):
            if "targets-dir" in seen:
                raise _UsageError("repeated flag --targets-dir")
            seen.add("targets-dir"); root = tok[14:]
        elif not after_dd and tok.startswith("--"):
            raise _UsageError(f"unknown option {tok}")
        elif not after_dd and tok in ("-h", "--help"):
            raise _UsageError("__help__")
        else:
            if src is not None:
                raise _UsageError("exactly one SRC is allowed")
            src = tok
        i += 1
    if src is None:
        raise _UsageError("missing SRC")
    if to is None:
        raise _UsageError("missing --to")
    parts = to.split(",")
    if any(not _TOKEN.match(p) for p in parts):
        raise _UsageError("--to tokens must match ^[a-z0-9][a-z0-9-]*$")
    if len(set(parts)) != len(parts):
        raise _UsageError("duplicate --to token")
    return {"src": src, "to": parts, "targets_dir": root, "json": "json" in seen}


def _check_explicit(path: Path, label: str, errors: list[str]) -> None:
    try:
        os.lstat(path)
    except FileNotFoundError:
        errors.append(f"{label}: missing")
        return
    except OSError:
        errors.append(f"{label}: unreadable")
        return
    if path.is_symlink():
        errors.append(f"{label}: symlink" + ("" if path.exists() else " (broken)"))
        return
    if label == "SRC" and not path.is_dir():
        errors.append("SRC: not a directory")
    if label == "TARGETS" and not path.is_dir():
        errors.append("TARGETS: not a directory")


def _normalize(text: str, roots: list[tuple[str, str]]) -> str:
    for raw, label in sorted(roots, key=lambda r: -len(r[0])):
        text = text.replace(raw, label)
    return text


def _clean(items: list[str], roots: list[tuple[str, str]]) -> list[str]:
    out: list[str] = []
    for item in items:
        value = _normalize(str(item), roots)
        if value not in out:
            out.append(value)
    return out


def _emit(envelope: dict[str, Any], json_mode: bool, code: int) -> int:
    if json_mode:
        sys.stdout.write(json.dumps(envelope, sort_keys=True, allow_nan=False) + "\n")
    else:
        if envelope.get("source"):
            s = envelope["source"]
            print(f"source: {s.get('id')} ({s.get('form')}) -> {s.get('machine')}")
        for r in envelope["rows"]:
            print(f"{r['id']} profile={r['profile']} status={r['status']} "
                  f"reason={r['reason']} next={r['next']}")
        for w in envelope["warnings"]:
            print(f"warning: {w}", file=sys.stderr)
        for e in envelope["errors"]:
            print(f"error: {e}", file=sys.stderr)
    return code


def _envelope(operation, ok, source, rows, errors, warnings) -> dict[str, Any]:
    return {"version": "port-report/1", "operation": operation, "ok": ok,
            "source": source, "rows": rows, "errors": errors,
            "warnings": warnings, "changes": []}


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    seg = _segment(argv)
    help_mode = any(t in ("--help", "-h") for t in seg)
    json_mode = "--json" in seg
    if help_mode:
        print(_USAGE)
        return 0
    try:
        opts = _parse(argv)
    except _UsageError as exc:
        if str(exc) == "__help__":
            print(_USAGE); return 0
        return _emit(_envelope(None, False, None, [], [str(exc)], []), json_mode, 2)
    src = Path(opts["src"]); root = Path(opts["targets_dir"]) if opts["targets_dir"] else validator_module.TARGETS_DIR
    roots: list[tuple[str, str]] = []
    for p, label in ((src, "SRC"), (root, "TARGETS")):
        try:
            roots.append((str(p.resolve()), label))
        except OSError:
            pass
        roots.append((str(p), label))
    root_errors: list[str] = []
    _check_explicit(src, "SRC", root_errors)
    _check_explicit(root, "TARGETS", root_errors)
    if root_errors:
        return _emit(_envelope("inspect", False, None, [], _clean(root_errors, roots), []), json_mode, 2)
    source, errors, warnings = inventory.load_source(src, root)
    if errors:
        return _emit(_envelope("inspect", False, None, [],
                               _clean(errors, roots), _clean(warnings, roots)), json_mode, 2)
    rows, twarnings = targets_mod.inspect_targets(opts["to"], root)
    warnings = _clean(warnings + twarnings, roots)
    ok = bool(rows) and all(r["status"] == "listed" for r in rows)
    return _emit(_envelope("inspect", ok, source, rows, [], warnings), json_mode, 0 if ok else 1)
