"""`dmk port` CLI: read-only `inspect` for showcase directories."""
from __future__ import annotations

import json
import math
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any

from dmk import validator as validator_module
from dmk.port import diff as diff_mod
from dmk.port import dossier as dossier_mod
from dmk.port import inventory, plan as plan_mod, prior as prior_mod, targets as targets_mod

_TOKEN = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")
_ABSPATH = re.compile(r"(?<![\w.])/(?:[^\s/'\":]+/)*[^\s/'\":]*")
_USAGE = ("usage: python3 -m dmk port inspect SRC --to ID[,ID...] [--dossier] [--targets-dir ROOT] [--json]\n"
          "       python3 -m dmk port plan SRC --to ID[,ID...] [--dossier] [--against BUNDLE]... "
          "[--diff PRIOR] [--targets-dir ROOT] [--json]")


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
    if not argv or argv[0] not in ("inspect", "plan"):
        raise _UsageError("port: expected subcommand 'inspect' or 'plan'")
    command = argv[0]
    rest, src, to, root, dossier = argv[1:], None, None, None, False
    against: list[str] = []
    diff_path: str | None = None
    seen: set[str] = set()
    after_dd, i = False, 0

    def take(name: str) -> str:
        nonlocal i
        if i + 1 >= len(rest) or rest[i + 1].startswith("-"):
            raise _UsageError(f"missing value for --{name}")
        i += 1
        return rest[i]

    while i < len(rest):
        tok = rest[i]
        if not after_dd and tok == "--":
            after_dd = True
        elif not after_dd and tok in ("--help", "-h"):
            raise _UsageError("__help__")
        elif not after_dd and tok == "--json":
            if "json" in seen:
                raise _UsageError("repeated flag --json")
            seen.add("json")
        elif not after_dd and tok == "--dossier":
            if "dossier" in seen:
                raise _UsageError("repeated flag --dossier")
            seen.add("dossier"); dossier = True
        elif not after_dd and tok in ("--to", "--targets-dir"):
            name = tok[2:]
            if name in seen:
                raise _UsageError(f"repeated flag --{name}")
            seen.add(name)
            if name == "to":
                to = take(name)
            else:
                root = take(name)
                if root == "":
                    raise _UsageError("empty --targets-dir")
        elif not after_dd and command == "plan" and tok.startswith("--against="):
            against.append(tok[10:])
            if tok[10:] == "":
                raise _UsageError("empty --against")
        elif not after_dd and command == "plan" and tok == "--against":
            against.append(take("against"))
        elif not after_dd and command == "plan" and tok.startswith("--diff="):
            if "diff" in seen:
                raise _UsageError("repeated flag --diff")
            seen.add("diff"); diff_path = tok[7:]
            if diff_path == "":
                raise _UsageError("empty --diff")
        elif not after_dd and command == "plan" and tok == "--diff":
            if "diff" in seen:
                raise _UsageError("repeated flag --diff")
            seen.add("diff"); diff_path = take("diff")
        elif not after_dd and tok.startswith("--to="):
            if "to" in seen:
                raise _UsageError("repeated flag --to")
            seen.add("to"); to = tok[5:]
        elif not after_dd and tok.startswith("--targets-dir="):
            if "targets-dir" in seen:
                raise _UsageError("repeated flag --targets-dir")
            seen.add("targets-dir"); root = tok[14:]
            if root == "":
                raise _UsageError("empty --targets-dir")
        elif not after_dd and tok.startswith("-"):
            raise _UsageError(f"unknown option")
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
    return {"command": command, "src": src, "to": parts, "targets_dir": root,
            "json": "json" in seen, "dossier": dossier, "against": against,
            "diff": diff_path}


def _check_explicit(path: Path, label: str, errors: list[str],
                    want_file: bool = False) -> None:
    try:
        st = os.lstat(path)  # before any resolution, distinguishes broken links
    except FileNotFoundError:
        errors.append(f"{label}: missing"); return
    except OSError:
        errors.append(f"{label}: unreadable"); return
    if stat.S_ISLNK(st.st_mode):
        errors.append(f"{label}: symlink" + ("" if path.exists() else " (broken)")); return
    if want_file:
        if not stat.S_ISREG(st.st_mode):
            errors.append(f"{label}: not a regular file")
    elif not stat.S_ISDIR(st.st_mode):
        errors.append(f"{label}: not a directory")


def _clean_json(v):
    if v is None or isinstance(v, (str, bool)):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, list):
        return [_clean_json(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _clean_json(x) for k, x in v.items() if isinstance(k, str)}
    return None


def _normalize(text: str, roots: list[tuple[str, str]]) -> str:
    for raw, label in sorted(roots, key=lambda r: -len(r[0])):
        if raw:
            # Replace only path-shaped occurrences: bounded on the left by a
            # non-path char and on the right by a path separator, end, or
            # punctuation -- never a bare word such as "invalid" in a
            # message like "SRC: invalid dossier".
            # Right boundary: path separator, end, or punctuation -- never
            # a plain space, so "invalid dossier" is left alone. A raw
            # value containing a separator is path-shaped, so whitespace
            # after it is fine.
            boundary = r"(?=[/\s\"'\)\]:,;]|$)" if "/" in raw else r"(?=[/\]\"'\)\]:,;]|$)"
            pattern = re.compile(r"(?<![\w.\-/])" + re.escape(raw) + boundary)
            text = pattern.sub(label, text)
    text = _ABSPATH.sub("PATH", text)
    return text


def _clean(items, roots):
    out = []
    for item in items:
        v = _normalize(str(item), roots)
        if v not in out:
            out.append(v)
    return out


def _emit(envelope, json_mode, code):
    envelope = _clean_json(envelope)
    if json_mode:
        sys.stdout.write(json.dumps(envelope, sort_keys=True, allow_nan=False) + "\n")
    else:
        if envelope.get("source"):
            s = envelope["source"]
            print(f"source: {s.get('id')} ({s.get('form')}) -> {s.get('machine')}")
        for r in envelope["rows"]:
            print(f"{r['id']} profile={r['profile']} status={r['status']} "
                  f"reason={r['reason']} next={r['next']}")
            for w in r.get("work", []):
                if "decision" in w.get("review", []):
                    print(f"missing decision: {r['id']} {w['id']} ({w['relation']})")
                if w.get("review"):
                    print(f"review: {r['id']} {w['id']} {','.join(w['review'])}")
        for c in envelope.get("changes", []):
            print(f"change: {c['id']} profile={c['profile']} "
                  f"feature={c['feature']} kind={c['kind']}")
        for w in envelope["warnings"]:
            print(f"warning: {w}", file=sys.stderr)
        for e in envelope["errors"]:
            print(f"error: {e}", file=sys.stderr)
    return code


def _envelope(operation, ok, source, rows, errors, warnings, changes=None):
    return {"version": "port-report/1", "operation": operation, "ok": ok,
            "source": source, "rows": rows, "errors": errors,
            "warnings": warnings, "changes": list(changes) if changes else []}


def _fail(environ, json_mode, command, roots, errors, warnings):
    return _emit(_envelope(command, False, None, [], _clean(errors, roots),
                           _clean(warnings, roots)), json_mode, 2)


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    seg = _segment(argv)
    help_mode = any(t in ("--help", "-h") for t in seg)
    json_mode = "--json" in seg
    if help_mode:
        print(_USAGE); return 0
    try:
        opts = _parse(argv)
    except _UsageError as exc:
        if str(exc) == "__help__":
            print(_USAGE); return 0
        return _emit(_envelope(None, False, None, [], [str(exc)], []), json_mode, 2)
    command = opts["command"]
    src = Path(opts["src"])
    explicit_root = opts["targets_dir"] is not None
    root = Path(opts["targets_dir"]) if explicit_root else validator_module.TARGETS_DIR
    against = [Path(a) for a in opts["against"]]
    prior_path = Path(opts["diff"]) if opts["diff"] is not None else None
    errors: list[str] = []
    _check_explicit(src, "SRC", errors, want_file=opts.get("dossier", False))
    if explicit_root:
        _check_explicit(root, "TARGETS", errors)
    for n, bundle in enumerate(against, 1):
        _check_explicit(bundle, f"AGAINST[{n}]", errors)
    if prior_path is not None:
        _check_explicit(prior_path, "PRIOR", errors, want_file=True)
    roots = [(str(p), label) for p, label in ((src, "SRC"), (root, "TARGETS"))] \
        + [(str(p.absolute()), label) for p, label in ((src, "SRC"), (root, "TARGETS"))]
    for n, bundle in enumerate(against, 1):
        roots += [(str(bundle), f"AGAINST[{n}]"), (str(bundle.absolute()), f"AGAINST[{n}]")]
    if prior_path is not None:
        roots += [(str(prior_path), "PRIOR"), (str(prior_path.absolute()), "PRIOR")]
    if errors:
        return _fail(None, json_mode, command, roots, errors, [])
    if opts.get("dossier"):
        source, errors, warnings = dossier_mod.load_dossier(src)
    else:
        source, errors, warnings = inventory.load_source(src, root)
    if errors:
        return _fail(None, json_mode, command, roots, errors, warnings)
    if opts.get("dossier") and against:
        return _fail(None, json_mode, command, roots,
                     ["--dossier cannot be combined with --against"], warnings)
    comparisons: dict[tuple[str, Any], dict] = {}
    if command == "plan" and against:
        try:
            comparisons, cwarnings = plan_mod.load_comparisons(
                [(f"AGAINST[{n}]", b) for n, b in enumerate(against, 1)],
                source.get("id"), root, opts["to"])
        except plan_mod.ComparisonError as exc:
            return _fail(None, json_mode, command, roots, [str(exc)], warnings)
        warnings = _clean(warnings + cwarnings, roots)
    prior = None
    if prior_path is not None:
        try:
            prior = prior_mod.validate_prior(prior_path, source)
        except prior_mod.PriorError as exc:
            return _fail(None, json_mode, command, roots, [str(exc)], warnings)
    try:
        rows, twarnings = targets_mod.inspect_targets(opts["to"], root)
    except Exception:
        rows, twarnings = [], ["pack: invalid pack data"]
    warnings = _clean(warnings + twarnings, roots)
    changes: list[dict] = []
    if command == "inspect":
        ok = bool(rows) and all(r["status"] == "listed" for r in rows)
    else:
        rows, ok = plan_mod.build_plan(rows, source, comparisons, warnings)
        warnings = _clean(warnings, roots)
        if prior is not None:
            current = _envelope("plan", ok, source, rows, [], warnings)
            changes = diff_mod.diff_reports(current, prior)
    if command == "inspect":
        return _emit(_envelope(command, ok, source, rows, [], warnings), json_mode, 0 if ok else 1)
    return _emit(_envelope(command, ok, source, rows, [], warnings, changes), json_mode, 0 if ok else 1)
