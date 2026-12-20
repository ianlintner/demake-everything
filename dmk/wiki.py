"""Generated platform wiki (roadmap G1) and strict site check.

The wiki module owns the site's containment policy, the shared QA report
reader, and the stage-driven list of expected routes.  ``dmk.web`` imports
this module; this module never imports ``dmk.web``.
"""
from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path, PurePosixPath
from typing import Any, Mapping
from urllib.parse import unquote, urlsplit

import yaml

from dmk.conformance import pack_status
from dmk.helpcards import build_help_card, render_help_card_html
from dmk.migrate import upgrade
from dmk.rules.artifacts import first_rom
from dmk.rules.profiles import effective_platform, load_profiles, validate_build_env
from dmk.validator import (load_showcase_ir, load_yaml, validate_demake,
                           validate_schema)
from dmk.wiki_md import render_markdown

WIKI_STAGE: int = 5

# ``WIKI_STAGE`` is an internal implementation counter, not the roadmap's
# ``G`` milestone number: stage 1 ships roadmap G1 (wiki pages), stage 2 ships
# roadmap G3 (printable help cards), stage 3 ships roadmap A8/G2 (the feature
# disposition matrix and the feature-death essays).  Map the counter to the
# user-visible label so the footer never claims a milestone that was not
# actually shipped.
_WIKI_STAGE_LABEL: dict[int, str] = {1: "G1", 2: "G3", 3: "A8/G2", 4: "G4-G6", 5: "G7"}
_REPO_ROOT = Path(__file__).resolve().parent.parent
_WIKI_DOC_DIR = _REPO_ROOT / "docs" / "wiki"
_CATALOG_DEFAULT = _WIKI_DOC_DIR / "catalog.yaml"
_WAVES = frozenset({"shipped", "1", "2", "3", "stretch"})
_STATUSES = frozenset({"shipped", "listed", "planned", "blocked", "stretch"})

# Capabilities in the order declared by schemas/source-spec.schema.json.
# Read from the schema at runtime so the matrix cannot silently drift from it.
_CAPABILITY_ORDER = (
    "network", "auth", "pointer", "keyboard_full", "filesystem", "database",
    "realtime_clock", "gpu_3d", "high_res_text", "audio_voice",
    "multitasking", "browser_dom",
)

FEATURE_DEATH_PAGES = (
    ("networking", "How Networking Dies"),
    ("auth", "How Auth Dies"),
    ("touch", "How Touch Dies"),
    ("gpu", "How GPU Dies"),
    ("notifications", "How Notifications Dies"),
)


def _capability_columns(schema_path: Path | None = None) -> list[str]:
    """Return the 12 source-spec capability ids, in schema order."""
    path = schema_path or (Path(__file__).resolve().parent.parent / "schemas"
                           / "source-spec.schema.json")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        caps = doc["properties"]["features"]["items"]["properties"]["requires"]["items"]["enum"]
        if isinstance(caps, list) and caps and all(isinstance(c, str) for c in caps):
            return list(caps)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        pass
    return list(_CAPABILITY_ORDER)

_SLUG_RE = re.compile(r"^[a-z0-9-]+$")
_REQUIRED_QA_BOOLS = ("ok", "any_non_blank", "any_motion", "all_asserts_ok")
_WIKI_LAYOUT_CSS = {
    "index": "../style.css",
    "platform": "../../style.css",
    "death": "../../style.css",
}
_WIKI_LAYOUT_HOME = {
    "index": "../index.html",
    "platform": "../../index.html",
    "death": "../../index.html",
}
_WIKI_DEATH_DIR = (Path(__file__).resolve().parent.parent / "docs" / "wiki"
                   / "feature-deaths")


# Explicit rank per slug (GB, GBC, SNES, NES); unlisted slugs follow, alphabetical.
SHOWCASE_ORDER = {"blockcraft-gb": 0, "blockcraft-gbc": 1, "blockcraft-snes": 2, "blockcraft-nes": 3}


def _showcase_sort_key(slug: str) -> tuple[int, str]:
    """The BlockCraft family first (GB, GBC, SNES, NES), everything else by slug.

    The hub manifest and the wiki share this order; `check_wiki` compares them.
    """
    return (SHOWCASE_ORDER.get(slug, 9), slug)


def _safe_slug(value: Any) -> bool:
    return isinstance(value, str) and bool(_SLUG_RE.fullmatch(value))


def parse_qa_report(path: Path) -> dict[str, Any]:
    """Read a showcase QA report with strict field types and contextual errors."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"{path}: cannot read QA report: {exc}") from exc
    try:
        raw = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{path}: malformed QA report JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: QA report must be a JSON object")
    out: dict[str, Any] = {}
    for key in _REQUIRED_QA_BOOLS:
        value = raw.get(key)
        if type(value) is not bool:
            raise ValueError(f"{path}: QA report {key} must be a boolean")
        out[key] = value
    frames = raw.get("frame_count")
    if type(frames) is not int or frames < 0:
        raise ValueError(f"{path}: QA report frame_count must be a non-negative integer")
    out["frame_count"] = frames
    rom = raw.get("rom")
    if rom is not None:
        if not isinstance(rom, str) or not rom:
            raise ValueError(f"{path}: QA report rom must be a non-empty string or null")
        out["rom"] = rom
    return out


def _lexical_relative(path: str, label: str) -> str:
    """Reject absolute paths and ``..`` before any filesystem join or read."""
    if not isinstance(path, str) or not path:
        raise ValueError(f"{label}: expected a non-empty relative path")
    pure = PurePosixPath(path.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"{label}: path must stay inside its directory: {path!r}")
    return path


def _within(root: Path, candidate: Path, label: str) -> Path:
    """Resolve a candidate and require it to be strictly inside ``root``."""
    base = root.resolve()
    resolved = candidate.resolve()
    if resolved == base or not resolved.is_relative_to(base):
        raise ValueError(f"{label}: path escapes {root}: {candidate}")
    return resolved


def _join_inside(root: Path, relative: str, label: str) -> Path:
    clean = _lexical_relative(relative, label)
    return _within(root, root / clean, label)


def _safe_manifest_yaml(path: Path, label: str) -> dict[str, Any] | None:
    """Read a YAML mapping only after its own path has been containment-checked."""
    try:
        doc = load_yaml(path)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
        raise ValueError(f"{label}: cannot read YAML: {exc}") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"{label}: expected a YAML mapping")
    return doc


def pack_containment_errors(pack_dir: Path, targets_dir: Path) -> list[str]:
    """Return every unsafe path reference in a pack, before any pack read.

    Callers must run this *before* ``pack_status``, ``load_target_platform``,
    schema validation, conformance reads or listing decisions.  A non-empty
    result means the pack must fail closed without following any reference.
    """
    errors: list[str] = []
    pack = Path(pack_dir)
    targets = Path(targets_dir)
    label = f"pack {pack.name}"
    if not _safe_slug(pack.name):
        return [f"{label}: unsafe pack id {pack.name!r}"]

    def check(relative: Any, where: str) -> None:
        try:
            _join_inside(pack, relative, f"{label} {where}")
        except ValueError as exc:
            errors.append(str(exc))

    check("platform.yaml", "platform.yaml")
    check("SOURCES.md", "SOURCES.md")
    check("conformance/demake-plan.yaml", "conformance/demake-plan.yaml")
    check("conformance/source-spec.yaml", "conformance/source-spec.yaml")
    if not targets.resolve().is_dir():
        errors.append(f"{label}: targets directory {targets} is not a directory")
    try:
        raw = load_yaml(pack / "platform.yaml")
    except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
        errors.append(f"{label}: cannot read platform.yaml: {exc}")
        return errors
    if not isinstance(raw, dict):
        errors.append(f"{label}: platform.yaml must contain a mapping")
        return errors
    profile_ids = raw.get("profiles") or []
    if not isinstance(profile_ids, list):
        errors.append(f"{label}: profiles must be a list")
        profile_ids = []
    for pid in [*profile_ids, raw.get("default_profile")]:
        if pid is None:
            continue
        if not _safe_slug(pid):
            errors.append(f"{label}: unsafe profile id {pid!r}")
            continue
        check(f"profiles/{pid}.yaml", f"profiles/{pid}.yaml")
        check(f"conformance/results/{pid}.json", f"conformance/results/{pid}.json")
    check("conformance/results/default.json", "conformance/results/default.json")

    def check_artifacts(doc: Any, where: str, root: Path) -> None:
        """Validate all artifact path fields in one document before any read."""
        if not isinstance(doc, Mapping):
            errors.append(f"{label} {where}: expected a YAML mapping")
            return
        entries = doc.get("artifacts") or []
        if isinstance(entries, Mapping):
            entries = [entries]  # v1 plan's single ``artifact`` mapping
        if not isinstance(entries, list):
            errors.append(f"{label} {where}: artifacts must be a list")
            return
        for i, artifact in enumerate(entries):
            if not isinstance(artifact, Mapping):
                errors.append(f"{label} {where}: artifacts[{i}] must be a mapping")
                continue
            for key in ("path", "rom_path"):
                if key not in artifact:
                    continue
                value = artifact[key]
                if not isinstance(value, str) or not value:
                    errors.append(f"{label} {where}: artifacts[{i}].{key} invalid")
                    continue
                ids: list[str | None] = [None] if not profile_ids else [
                    p if isinstance(p, str) else None for p in profile_ids
                ]
                for pid in ids:
                    expanded = value.replace("{profile}", str(pid or "default"))
                    if "{profile}" in expanded or not _safe_slug(pid or "default"):
                        errors.append(
                            f"{label} {where}: artifacts[{i}].{key} has an unsafe profile"
                        )
                        continue
                    try:
                        _join_inside(root, expanded,
                                     f"{label} {where} artifacts[{i}].{key}")
                    except ValueError as exc:
                        errors.append(str(exc))

    check_artifacts(raw, "platform.yaml", pack)
    for source in ("conformance/demake-plan.yaml", "conformance/source-spec.yaml"):
        path = pack / source
        if not path.is_file():
            continue
        try:
            doc = load_yaml(path)
        except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
            errors.append(f"{label} {source}: cannot read YAML: {exc}")
            continue
        check_artifacts(doc, source, pack / "conformance")
        if isinstance(doc, Mapping) and isinstance(doc.get("artifact"), Mapping):
            check_artifacts({"artifacts": [doc["artifact"]]}, source, pack / "conformance")
    return errors


def _showcase_containment_errors(showcase_dir: Path, targets_dir: Path) -> list[str]:
    """Validate every path a showcase may follow, before reading or listing."""
    errors: list[str] = []
    showcase = Path(showcase_dir)
    targets = Path(targets_dir)
    label = f"showcase {showcase.name}"
    if not _safe_slug(showcase.name):
        return [f"{label}: unsafe showcase slug {showcase.name!r}"]
    for rel in ("source-spec.yaml", "demake-plan.yaml", "qa/qa-contact-sheet.png",
                "qa/qa-clip.mp4", "qa/qa-report.json"):
        try:
            _join_inside(showcase, rel, f"{label} {rel}")
        except ValueError as exc:
            errors.append(str(exc))
    plan_path = showcase / "demake-plan.yaml"
    if not plan_path.is_file():
        return errors
    try:
        plan = load_yaml(plan_path)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
        errors.append(f"{label}: cannot read demake-plan.yaml: {exc}")
        return errors
    if not isinstance(plan, dict):
        errors.append(f"{label}: demake-plan.yaml must contain a mapping")
        return errors
    target_id = plan.get("target_id")
    if not _safe_slug(target_id):
        errors.append(f"{label}: unsafe target_id {target_id!r}")
    else:
        errors.extend(pack_containment_errors(targets / str(target_id), targets))
    profile_ids: set[str | None] = {None}
    pack_platform = targets / str(target_id) / "platform.yaml" if _safe_slug(target_id) else None
    if pack_platform is not None and pack_platform.is_file():
        try:
            pack_raw = load_yaml(pack_platform)
            if isinstance(pack_raw, dict) and isinstance(pack_raw.get("profiles"), list):
                profile_ids |= {
                    p for p in pack_raw["profiles"] if _safe_slug(p)
                }
        except (OSError, UnicodeError, yaml.YAMLError, ValueError):
            pass  # pack errors are reported by the pack preflight
    for i, artifact in enumerate(plan.get("artifacts") or []):
        if not isinstance(artifact, dict):
            errors.append(f"{label}: artifacts[{i}] must be a mapping")
            continue
        raw_path = artifact.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            errors.append(f"{label}: artifacts[{i}].path invalid")
            continue
        for pid in profile_ids:
            expanded = raw_path.replace("{profile}", str(pid or "default"))
            if "{profile}" in expanded:
                errors.append(f"{label}: artifacts[{i}].path has an unsafe profile")
                continue
            try:
                _join_inside(showcase, expanded, f"{label} artifacts[{i}].path")
            except ValueError as exc:
                errors.append(str(exc))
    # v1 plans carry artifact.rom_path; validate it too (tests/fixtures/v1).
    v1_artifact = plan.get("artifact")
    if isinstance(v1_artifact, dict) and isinstance(v1_artifact.get("rom_path"), str):
        try:
            _join_inside(showcase, v1_artifact["rom_path"], f"{label} artifact.rom_path")
        except ValueError as exc:
            errors.append(str(exc))
    return errors


def is_pack_listed(pack_dir: Path, platform: str | None = None, *,
                   targets_dir: Path | None = None) -> bool:
    """Containment gate in front of the listing rule; ``platform`` is ignored."""
    pack = Path(pack_dir)
    targets = Path(targets_dir) if targets_dir is not None else pack.parent
    if pack_containment_errors(pack, targets):
        return False
    return bool(pack_status(pack)[0])


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _wiki_search_markup() -> str:
    """Stage-5 search box embedded in the wiki index header."""
    return (
        '<div id="wiki-search" data-wiki-search data-index-url="search-index.json">'
        '<label for="wiki-search-input">Search Wiki</label>'
        '<input id="wiki-search-input" type="search" />'
        '<div id="wiki-search-status" role="status" aria-live="polite"></div>'
        '<ul id="wiki-search-results"></ul>'
        '</div>'
    )


def _page_shell(title: str, body: str, *, depth: str, search: bool = False) -> str:
    css = _WIKI_LAYOUT_CSS[depth]
    home = _WIKI_LAYOUT_HOME[depth]
    header = (
        f'<span class="brand">{_esc(title)}</span>\n'
        f'<a class="btn btn-ghost" href="{home}">Showcase Hub</a>'
        + ("\n" + _wiki_search_markup() if search and WIKI_STAGE >= 5 else "")
    )
    script = '\n<script src="../wiki-search.js"></script>' if search and WIKI_STAGE >= 5 else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<link rel="stylesheet" href="{css}">
</head>
<body>
<header class="topbar">
{header}
</header>
<main class="wiki-main">
{body}
</main>
<footer class="footer">Demake Everything — generated platform wiki ({_WIKI_STAGE_LABEL.get(WIKI_STAGE, f"G{WIKI_STAGE}")})</footer>{script}
</body>
</html>
"""


def _section(title: str, body: str) -> str:
    # Section titles are fixed module constants, not pack-controlled strings.
    return f'<section class="card"><h2>{title}</h2>{body}</section>'


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{_esc(v)}</td>" for v in row) + "</tr>"
                   for row in rows)
    return f'<table class="ctrl-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _pack_load(pack: Path, targets: Path, warnings: list[str]) -> tuple[dict[str, Any] | None, list[str], bool]:
    """Return (base platform, local errors, unsafe) for one pack."""
    errors: list[str] = []
    containment = pack_containment_errors(pack, targets)
    if containment:
        errors.extend(containment)
        return None, errors, True
    label = f"targets/{pack.name}/platform.yaml"
    try:
        raw = load_yaml(pack / "platform.yaml")
    except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError,
            yaml.YAMLError, OSError) as exc:
        return None, [f"[{label}] cannot read platform.yaml: {exc}"], False
    if not isinstance(raw, Mapping):
        return None, [f"[{label}] platform.yaml must contain a mapping"], False
    version = str(raw.get("schema_version", ""))
    base: dict[str, Any] | None = None
    if version == "1.0":
        errors.extend(validate_schema(dict(raw), "platform-spec", label, version="1.0"))
        warnings.append(f"schema 1.0 is deprecated; run dmk migrate {pack / 'platform.yaml'}")
        if not errors:
            try:
                base = upgrade(dict(raw))
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                errors.append(f"[{label}] migration error: {exc}")
            if base is not None:
                errors.extend(validate_schema(base, "platform-spec", label))
    elif version == "2.0":
        base = dict(raw)
        errors.extend(validate_schema(base, "platform-spec", label))
    else:
        errors.append(
            f"[{label}] schema error at schema_version: unsupported version {version!r}"
        )
    if base is not None:
        build_env = base.get("build_env")
        if build_env is not None:
            if isinstance(build_env, Mapping):
                errors.extend(validate_build_env(build_env, label))
            else:
                errors.append(f"[{label}] schema error at build_env: must be an object")
        profiles_val = base.get("profiles")
        if isinstance(profiles_val, list) and profiles_val:
            try:
                loaded = load_profiles(base, pack / "platform.yaml", errors)
            except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError,
                    yaml.YAMLError, OSError) as exc:
                errors.append(f"[{label}] profiles: {exc}")
                loaded = {}
            for pid in profiles_val:
                if not isinstance(pid, str) or not _safe_slug(pid):
                    errors.append(f"[{label}] unsafe profile id {pid!r}")
                    continue
                try:
                    merged = effective_platform(base, pid,
                                                platform_path=pack / "platform.yaml",
                                                profiles=loaded)
                    if not bool(merged.get("display")):
                        errors.append(f"[{pid}] display: every selected profile must supply a complete display")
                    errors.extend(validate_schema(merged, "platform-spec", label))
                except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError,
                        yaml.YAMLError, OSError) as exc:
                    errors.append(f"[{pid}] {exc}")
    return base, errors, False


def _subtable(title: str, data: Any, fields: list[str]) -> str:
    if not isinstance(data, Mapping):
        return f"<p>{_esc(title)}: Not specified</p>"
    rows = [[str(field), data.get(field, "Not specified")] for field in fields]
    return _table([title, "Value"], rows)


def _wiki_showcases(showcases_dir: Path, targets_dir: Path) -> list[tuple[str, dict, dict, dict]]:
    """Return (slug, source, plan, platform) tuples for every valid showcase."""
    found: list[tuple[str, dict, dict, dict]] = []
    if not showcases_dir.is_dir():
        return found
    for child in sorted(showcases_dir.iterdir()):
        if not child.is_dir() or not _safe_slug(child.name):
            continue
        if not (child / "demake-plan.yaml").is_file():
            continue
        try:
            errors = _showcase_containment_errors(child, targets_dir)
            if errors:
                continue
            plan = load_yaml(child / "demake-plan.yaml")
            target_id = str(plan.get("target_id", ""))
            if not _safe_slug(target_id):
                continue
            if pack_containment_errors(targets_dir / target_id, targets_dir):
                continue
            if not is_pack_listed(targets_dir / target_id, targets_dir=targets_dir):
                continue
            res = validate_demake(child, targets_dir=targets_dir)
            if not res.ok:
                continue
            local_warnings: list[str] = []
            warnings = [*res.warnings]
            source, plan, platform = load_showcase_ir(
                child, targets_dir=targets_dir, warnings=warnings
            )
            local_warnings.extend(warnings)
            rom = first_rom(plan.get("artifacts", []))
            if rom is None:
                continue
            profile_id = platform.get("profile")
            raw_path = str(rom.get("path", ""))
            rel = raw_path.replace("{profile}", str(profile_id)) if profile_id else raw_path
            rom_path = _join_inside(child, rel, f"showcase {child.name} ROM")
            if not rom_path.is_file():
                continue
            found.append((child.name, source, plan, platform))
        except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError,
                yaml.YAMLError, OSError):
            continue
    found.sort(key=lambda item: _showcase_sort_key(item[0]))
    return found


def _manifest_showcases(out_dir: Path, manifest: dict[str, Any] | None,
                        targets_dir: Path,
                        warnings: list[str]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Resolve the exact showcase set from a manifest, in manifest order.

    Returns ``(entries, doc)`` where ``doc`` is the resolved full manifest (or
    ``None`` when no manifest could be read); ``entries`` holds the dict objects
    in ``doc["showcases"]`` so in-place backfills are visible to the caller.
    """
    doc: dict[str, Any] | None = manifest
    if manifest is None:
        existing = out_dir / "manifest.json"
        if existing.is_file():
            try:
                candidate = json.loads(existing.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValueError) as exc:
                warnings.append(f"manifest.json is malformed, no showcases: {exc}")
                return [], None
            if not isinstance(candidate, dict) or not isinstance(candidate.get("showcases"), list):
                warnings.append("manifest.json has no showcases list")
                return [], None
            doc = candidate
        else:
            return [], None
    assert doc is not None
    entries = doc.get("showcases")
    if not isinstance(entries, list):
        warnings.append("manifest showcases is not a list")
        return [], doc
    slugs = [e.get("slug") if isinstance(e, dict) else None for e in entries]
    counts = {slug: slugs.count(slug) for slug in slugs}
    for slug, count in counts.items():
        if count > 1:
            warnings.append(f"duplicate manifest showcase slug {slug!r}; omitting all its entries")
    return ([e for e in entries
             if isinstance(e, dict) and _safe_slug(e.get("slug"))
             and counts.get(e.get("slug"), 0) == 1], doc)


def _help_card_profile_status(entry: dict[str, Any],
                              effective_platform: dict[str, Any]) -> tuple[str, Any]:
    """Classify one manifest entry against its resolved effective platform.

    Returns ``(status, effective_profile)`` where ``status`` is one of:

    - ``"ok"``: ``profile_id`` is present and agrees — a card is rendered and
      therefore expected.
    - ``"legacy"``: ``profile_id`` is absent (a pre-help-card manifest) — the
      card is still rendered, but the manifest must be backfilled to carry the
      value before the site can be strictly verified.
    - ``"disagree"``: ``profile_id`` is present but differs from the effective
      platform profile — the card is skipped and must not be expected.

    ``build_wiki`` and ``check_wiki`` both consult this so the set of cards a
    build emits and the set a check expects can never diverge.
    """
    effective_profile = effective_platform.get("profile")
    if "profile_id" not in entry:
        return "legacy", effective_profile
    if entry.get("profile_id") != effective_profile:
        return "disagree", effective_profile
    return "ok", effective_profile


def _index_page(packs: list[tuple[Path, str]], warnings: list[str],
                help_cards: list[tuple[str, dict[str, Any]]] | None = None,
                *, deaths: bool = False) -> str:
    if WIKI_STAGE == 1:
        body = [
            '<h1>Demake Everything Wiki</h1>',
            '<p>Generated reference pages for every target pack in the repository.</p>',
            '<h2>Target Packs</h2>',
            '<ul>',
        ]
        for pack, name in packs:
            body.append(
                f'<li><a href="platforms/{_esc(pack.name)}.html">{_esc(name or pack.name)}</a></li>'
            )
        body.append('</ul>')
    else:
        body = [
            '<h1>Demake Everything Wiki</h1>',
            '<p>Generated reference pages for every target pack in the repository.</p>',
            '<h2>Target Packs</h2>',
            '<ul>',
        ]
        for pack, name in packs:
            body.append(
                f'<li><a href="platforms/{_esc(pack.name)}.html">{_esc(name or pack.name)}</a></li>'
            )
        body.append('</ul>')
        body.append('<h2>Showcase Help Cards</h2>')
        if help_cards:
            body.append('<ul>')
            for slug, card in help_cards:
                body.append(
                    f'<li><a href="cards/{_esc(slug)}.html">'
                    f'{_esc(card.get("title", slug))} — Help Card</a>'
                    f' <span class="muted">{_esc(card.get("target_name", ""))}</span></li>'
                )
            body.append('</ul>')
        else:
            body.append('<p>No showcase help cards are available.</p>')
    if WIKI_STAGE >= 4:
        body.append('<h2>Guides &amp; Timeline</h2>')
        body.append('<ul>')
        for href, label in (("add-target.html", "Add a target"),
                            ("glossary.html", "Glossary"),
                            ("timeline.html", "Platform timeline")):
            body.append(f'<li><a href="{href}">{label}</a></li>')
        body.append('</ul>')
    if WIKI_STAGE >= 3 and deaths:
        body.append('<h2>Matrix &amp; Feature Deaths</h2>')
        body.append('<p><a href="matrix.html">Showcase Feature Disposition Matrix '
                    'and Platform Capability Matrix</a></p>')
        body.append('<h3>Feature Death Essays</h3>')
        body.append('<ul>')
        for slug, title in FEATURE_DEATH_PAGES:
            body.append(f'<li><a href="deaths/{slug}.html">{_esc(title)}</a></li>')
        body.append('</ul>')
    return _page_shell("Demake Everything Wiki", "\n".join(body), depth="index", search=True)


def _pack_page(pack: Path, base: dict[str, Any] | None, local_errors: list[str],
               unsafe: bool, targets: Path, warnings: list[str]) -> str:
    label = f"targets/{pack.name}/platform.yaml"
    parts: list[str] = [f'<h1>{_esc(base.get("name", pack.name) if base else pack.name)}</h1>']
    listed, reason = (False, "Listing not evaluated (unsafe path)")
    if not unsafe:
        try:
            listed, reason = pack_status(pack)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            reason = f"unreadable conformance data: {type(exc).__name__}: {exc}"
    badge = "Listed" if listed else "Unlisted"
    results: list[dict[str, Any]] = []
    if not unsafe and base is not None:
        results_dir = pack / "conformance" / "results"
        if results_dir.is_dir():
            for result_file in sorted(results_dir.glob("*.json")):
                try:
                    raw_result = json.loads(result_file.read_text(encoding="utf-8"))
                except (OSError, UnicodeError, ValueError):
                    continue
                if isinstance(raw_result, dict):
                    results.append(raw_result)

    def evidence(value: Any) -> str:
        if value is None:
            return "Not specified"
        if isinstance(value, (dict, list)):
            return json.dumps(value, sort_keys=True)
        return str(value)

    meta = [["Pack id", pack.name],
            ["Era", base.get("era", "Not specified") if base else "Not specified"],
            ["Listing", badge],
            ["Reason", reason]]
    if not listed:
        parts.append(f'<p class="warning">{_esc(reason)}</p>')
    if local_errors:
        meta.append(["Input Validity", "Invalid platform/profile input"])
        detail = "; ".join(local_errors)
        parts.append(
            '<div class="warning"><strong>Invalid platform/profile input</strong>: '
            f'{_esc(detail)}</div>'
        )
    meta_body = _table(["Field", "Value"], meta)
    if results:
        meta_body += _table(
            ["Profile", "ok", "artifact_sha256", "qa_run_id", "probes"],
            [[r.get("profile") or "default", evidence(r.get("ok")),
              evidence(r.get("artifact_sha256")), evidence(r.get("qa_run_id")),
              evidence(r.get("probes"))] for r in results],
        )
        meta_body += '<p class="muted">Recorded result (not independently revalidated)</p>'
    parts.append(_section("Metadata", meta_body))

    if unsafe or base is None:
        # Invalid input is reported above; no optional sections are invented.
        return _page_shell(pack.name, "\n".join(parts), depth="platform")

    hardware = base.get("hardware")
    display = base.get("display")
    hw_rows = [[k, (hardware or {}).get(k, "Not specified")]
               for k in ("cpu", "ram_kb", "vram_kb", "audio_channels")]
    disp_rows = [[k, (display or {}).get(k, "Not specified")]
                 for k in ("ui_paradigm", "width", "height", "max_colors", "charset")]
    hw_body = _table(["Hardware", "Value"], hw_rows) + _table(["Display", "Value"], disp_rows)
    if base.get("profiles"):
        try:
            loaded = load_profiles(base, pack / "platform.yaml")
        except (OSError, ValueError, KeyError, TypeError, AttributeError,
                yaml.YAMLError) as exc:
            loaded = {}
            hw_body += f'<p class="warning">{_esc(exc)}</p>'
        for pid in base["profiles"]:
            if not _safe_slug(pid) or pid not in loaded:
                continue
            try:
                merged = effective_platform(base, pid, platform_path=pack / "platform.yaml",
                                            profiles=loaded)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                hw_body += f'<p class="warning">{_esc(exc)}</p>'
                continue
            hw_body += f"<h3>Profile: {_esc(pid)}</h3>" + _table(
                ["Field", "Value"],
                [[k, (merged.get("display") or {}).get(k, "Not specified")]
                 for k in ("ui_paradigm", "width", "height", "max_colors", "charset")]
                + [[k, (merged.get("hardware") or {}).get(k, "Not specified")]
                   for k in ("cpu", "ram_kb", "vram_kb", "audio_channels")],
            )
    parts.append(_section("Hardware & Display", hw_body))

    inputs = base.get("input") or {}
    input_rows = [[k, (inputs.get(k) if isinstance(inputs, Mapping) else None)
                   or "Not specified"] for k in ("buttons", "keyboard", "pointer")]
    caps = base.get("capabilities") or {}
    cap_rows = [[k, caps.get(k, "Not specified") if isinstance(caps, Mapping)
                 else "Not specified"] for k in (
        "network", "auth", "pointer", "keyboard_full", "filesystem", "database",
        "realtime_clock", "gpu_3d", "high_res_text", "audio_voice",
        "multitasking", "browser_dom",
    )]
    parts.append(_section("Input & Capabilities",
                          _table(["Input", "Value"], input_rows)
                          + _table(["Capability", "Value"], cap_rows)))

    artifacts = base.get("artifacts") or []
    art_rows = [[a.get("kind", "Not specified"), a.get("format", "Not specified"),
                 a.get("verifier", "Not specified"),
                 json.dumps(a.get("limits", {}), sort_keys=True)]
                for a in artifacts if isinstance(a, Mapping)]
    toolchain = base.get("toolchain") or {}
    tc_rows = [[k, (toolchain.get(k) if isinstance(toolchain, Mapping) else None)
                or "Not specified"] for k in ("name", "build_script", "version")]
    parts.append(_section("Artifacts & Toolchain",
                          _table(["Kind", "Format", "Verifier", "Limits"], art_rows)
                          + _table(["Toolchain", "Value"], tc_rows)))

    guidelines = base.get("guidelines") or []
    if isinstance(guidelines, list) and guidelines:
        guide = "<ul>" + "".join(f"<li>{_esc(g)}</li>" for g in guidelines) + "</ul>"
    else:
        guide = "<p>Not specified</p>"
    parts.append(_section("Guidelines", guide))

    notes_path = None
    try:
        candidate = _join_inside(
            Path(__file__).resolve().parent.parent / "docs" / "wiki" / "notes",
            f"{pack.name}.md", f"notes for {pack.name}"
        )
        if candidate.is_file():
            notes_path = candidate
    except ValueError:
        pass
    if notes_path is not None:
        try:
            notes = render_markdown(notes_path.read_text(encoding="utf-8"))
            parts.append(_section("Notes", notes))
        except (OSError, UnicodeError) as exc:
            warnings.append(f"{pack.name}: cannot read notes: {exc}")

    sources_path = pack / "SOURCES.md"
    if sources_path.is_file():
        try:
            sources = render_markdown(sources_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            sources = f'<p class="warning">{_esc(exc)}</p>'
    else:
        sources = '<p class="warning">Missing SOURCES.md</p>'
        warnings.append(f"{pack.name}: Missing SOURCES.md")
    parts.append(_section("Sources", sources))
    return _page_shell(pack.name, "\n".join(parts), depth="platform")


_NOT_DECLARED = "Feature not declared in this port"
_NO_PORT = "No selected port"


def _feature_meta(feature: Mapping[str, Any]) -> tuple[Any, ...]:
    """Comparable identity of a source-spec feature across ports."""
    requires = feature.get("requires") or []
    return (feature.get("name"), feature.get("priority"),
            tuple(requires) if isinstance(requires, list) else requires)


def _showcase_header(slug: str, plan: Mapping[str, Any],
                     profile_id: Any) -> str:
    target = str(plan.get("target_id", ""))
    if profile_id:
        return f"{slug} ({target}/{profile_id})"
    return f"{slug} ({target})"


def _disposition_cell(disp: Mapping[str, Any] | None,
                      feature: Mapping[str, Any] | None = None) -> str:
    if disp is None:
        return _NOT_DECLARED
    parts: list[str] = []
    if feature is not None:
        # Keep each port's own feature metadata visible even when two ports
        # disagree about the same feature id.
        requires = feature.get("requires") or []
        if not isinstance(requires, list):
            requires = [requires]
        parts.append(
            f"Feature: {feature.get('name', 'Not specified')} "
            f"[{feature.get('priority', 'Not specified')}] "
            f"requires: {', '.join(str(r) for r in requires) or 'none'}"
        )
    parts.append(f"Action: {disp.get('action', 'Not specified')}")
    replacement = disp.get("era_replacement")
    if replacement:
        parts.append(f"Era replacement: {replacement}")
    rationale = disp.get("rationale")
    if rationale:
        parts.append(f"Rationale: {rationale}")
    return " | ".join(parts)


def _showcase_matrix(resolved: Mapping[str, tuple[dict, dict, dict]],
                     entries: list[dict[str, Any]],
                     packs: list[tuple[Path, str, dict[str, Any] | None, list[str], bool]],
                     warnings: list[str]) -> str:
    """Render the per-source feature disposition table(s)."""
    # Columns are chosen per source id, preserving manifest order.
    ordered: dict[str, list[str]] = {}
    for entry in entries:
        slug = entry.get("slug")
        if not _safe_slug(slug) or str(slug) not in resolved:
            continue
        slug = str(slug)
        source_id = str(resolved[slug][0].get("id", ""))
        if source_id and slug not in ordered.setdefault(source_id, []):
            ordered[source_id].append(slug)

    out: list[str] = []
    for source_id, slugs in ordered.items():
        # A pack without a selected port for this source still gets a bare
        # pack_id column with an explicit "No selected port" cell.
        ported_targets = {str(resolved[s][1].get("target_id", "")) for s in slugs}
        extra_packs = [p for p, _name, base, errors, unsafe in packs
                       if p.name not in ported_targets and not errors and not unsafe
                       and base is not None]
        headers = ["Feature ID"]
        metadata: list[dict[str, Mapping[str, Any]]] = []
        disp_by_slug: dict[str, dict[str, Mapping[str, Any]]] = {}
        for slug in slugs:
            source, plan, platform = resolved[slug]
            headers.append(_showcase_header(slug, plan, platform.get("profile")))
            feature_map = {str(f.get("id")): f for f in source.get("features", [])
                           if isinstance(f, Mapping) and f.get("id") is not None}
            metadata.append(feature_map)
            disp_map: dict[str, Mapping[str, Any]] = {}
            for disp in plan.get("dispositions", []):
                if isinstance(disp, Mapping) and disp.get("feature_id") is not None:
                    disp_map[str(disp["feature_id"])] = disp
            disp_by_slug[slug] = disp_map
        for pack in extra_packs:
            headers.append(pack.name)

        # Union of feature ids across this source's selected showcases.
        feature_ids: list[str] = []
        for feature_map in metadata:
            for fid in feature_map:
                if fid not in feature_ids:
                    feature_ids.append(fid)

        rows: list[list[str]] = []
        for fid in feature_ids:
            row = [fid]
            for index, slug in enumerate(slugs):
                row.append(_disposition_cell(disp_by_slug[slug].get(fid),
                                             metadata[index].get(fid)))
            row.extend([_NO_PORT] * len(extra_packs))
            rows.append(row)

        # Same feature id with differing name/priority/requires is a visible
        # conflict; retain each column's metadata and report the disagreement.
        diagnostics: list[str] = []
        for fid in feature_ids:
            signatures = {slug: _feature_meta(m[fid])
                          for slug, m in zip(slugs, metadata) if fid in m}
            if len(set(signatures.values())) > 1:
                detail = "; ".join(
                    f"{slug}: name={sig[0]!r}, priority={sig[1]!r}, requires={list(sig[2])!r}"
                    for slug, sig in signatures.items()
                )
                diagnostics.append(
                    f"Metadata conflict for feature '{fid}' across ports: {detail}"
                )
        title = f"Source: {source_id}"
        if diagnostics:
            warnings.extend(diagnostics)
            diag_html = "".join(f'<p class="warning">{_esc(d)}</p>' for d in diagnostics)
            table = diag_html + _table(headers, rows)
        else:
            table = _table(headers, rows)
        out.append(_section(title, table))
    if not out:
        out.append(_section("Showcase Feature Disposition Matrix",
                            "<p>No selected showcases are available.</p>"))
    return "".join(out)


def _platform_matrix(packs: list[tuple[Path, str, dict[str, Any] | None, list[str], bool]]) -> str:
    caps = _capability_columns()
    headers = ["Pack", "Listing"] + caps
    rows: list[list[str]] = []
    for pack, name, base, errors, unsafe in packs:
        profiles = (base or {}).get("profiles") or []
        pack_cell = pack.name
        if isinstance(profiles, list) and profiles:
            pack_cell += " (" + ", ".join(str(p) for p in profiles) + ")"
        listed = False
        if not errors and not unsafe and base is not None:
            # Never consult pack_status for unsafe input (same gate as build_wiki).
            try:
                listed, _reason = pack_status(pack)
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        badge = "Listed" if listed else "Unlisted"
        row = [pack_cell, badge]
        if errors or unsafe or base is None:
            row.extend(["Diagnostic: invalid pack input"] * len(caps))
            rows.append(row)
            continue
        capabilities = base.get("capabilities") or {}
        row.extend([str(capabilities.get(cap, "Not specified"))
                    if isinstance(capabilities, Mapping) else "Not specified"
                    for cap in caps])
        rows.append(row)
    return _section("Platform Capability Matrix", _table(headers, rows))


def _matrix_page(resolved: Mapping[str, tuple[dict, dict, dict]],
                 entries: list[dict[str, Any]],
                 packs: list[tuple[Path, str, dict[str, Any] | None, list[str], bool]],
                 warnings: list[str]) -> str:
    body = [
        "<h1>Feature Matrix</h1>",
        "<p><a href=\"../index.html\">Wiki index</a></p>",
        _showcase_matrix(resolved, entries, packs, warnings),
        _platform_matrix(packs),
    ]
    return _page_shell("Feature Matrix", "\n".join(body), depth="index")


def _death_page(slug: str, fallback_title: str) -> str:
    path = _WIKI_DEATH_DIR / f"{slug}.md"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        warnings = f'<p class="warning">Cannot read feature-death essay: {_esc(exc)}</p>'
        body = f"<h1>{_esc(fallback_title)}</h1>{warnings}"
    else:
        body = render_markdown(text)
    nav = ('<p><a href="../../index.html">Showcase Hub</a> · '
           '<a href="../index.html">Wiki index</a> · '
           '<a href="../matrix.html">Feature Matrix</a></p>')
    return _page_shell(fallback_title, nav + body, depth="death")


def _catalog_enabled(catalog_path: Path | None, targets: Path) -> bool:
    """Full roadmap validation applies to the real site or an explicit catalog.

    Legacy synthetic-site tests use a subset of the repository packs; applying
    the whole 82-row catalogue to them would report stale statuses for packs
    the fixture intentionally omits.
    """
    if catalog_path is not None:
        return True
    try:
        return Path(targets).resolve() == (_REPO_ROOT / "targets").resolve()
    except OSError:
        return False


def _load_catalog(catalog_path: Path | None = None) -> list[dict[str, Any]]:
    """Read the roadmap catalogue: a top-level YAML list of entry mappings."""
    path = Path(catalog_path) if catalog_path is not None else _CATALOG_DEFAULT
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
        raise ValueError(f"catalog {path}: cannot read YAML: {exc}") from exc
    if not isinstance(doc, list):
        raise ValueError(f"catalog {path}: expected a top-level list")
    return doc


def _catalog_problems(entries: list[Any]) -> list[str]:
    """Validate catalogue shape; never consult it for shipping evidence."""
    problems: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        label = f"catalog[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{label}: expected a mapping")
            continue
        ident = entry.get("id")
        if not _safe_slug(ident):
            problems.append(f"{label}: invalid id {ident!r}")
        elif ident in seen:
            problems.append(f"{label}: duplicate id {ident!r}")
        else:
            seen.add(ident)
        for key in ("machine", "defining_limits"):
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                problems.append(f"{label}: {key} must be a non-empty string")
        if type(entry.get("year")) is not int:
            problems.append(f"{label}: year must be an integer")
        if entry.get("wave") not in _WAVES:
            problems.append(f"{label}: invalid wave {entry.get('wave')!r}")
        if entry.get("status") not in _STATUSES:
            problems.append(f"{label}: invalid status {entry.get('status')!r}")
        for key in ("toolchain", "qa_emulator"):
            value = entry.get(key)
            if value is not None and not isinstance(value, str):
                problems.append(f"{label}: {key} must be a string or null")
        for key in ("notes", "year_label", "pack_id", "profile_id"):
            value = entry.get(key)
            if value is not None and (not isinstance(value, str) or not value):
                problems.append(f"{label}: {key} must be a non-empty string when present")
        for key in ("pack_id", "profile_id"):
            value = entry.get(key)
            if value is not None and not _safe_slug(value):
                problems.append(f"{label}: invalid {key} {value!r}")
        if "profile_id" in entry and entry.get("profile_id") is not None \
                and "pack_id" not in entry:
            problems.append(f"{label}: profile_id requires an explicit pack_id")
        if isinstance(entry.get("year_label"), str) and entry["year_label"].endswith("s") \
                and entry["year_label"][:4].isdigit():
            if "year_label" in entry and type(entry.get("year")) is int \
                    and entry["year"] != int(entry["year_label"][:4]):
                problems.append(f"{label}: year and year_label disagree")
    return problems


def _qa_qualifies(showcase: Path, plan: dict[str, Any], platform: dict[str, Any]) -> bool:
    """True only when a ROM-bound QA report passes for this selected showcase."""
    rom = first_rom(plan.get("artifacts", []))
    if rom is None or not isinstance(rom.get("path"), str) or not rom["path"]:
        return False
    profile = platform.get("profile")
    rel = rom["path"].replace("{profile}", str(profile or "default"))
    if "{profile}" in rel:
        return False
    try:
        rom_path = _join_inside(showcase, rel, f"showcase {showcase.name} ROM")
    except ValueError:
        return False
    if not rom_path.is_file():
        return False
    report_path = showcase / "qa" / "qa-report.json"
    try:
        qa = parse_qa_report(report_path)
    except ValueError:
        return False
    if not all(qa.get(key) is True for key in _REQUIRED_QA_BOOLS):
        return False
    if qa.get("frame_count", -1) < 0 or qa.get("rom") != rom_path.name:
        return False
    return True


def _timeline_rows(entries: list[Any], packs: dict[str, dict[str, Any]],
                   listed: set[str], cards: set[str],
                   showcases_dir: Path,
                   resolved: dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]],
                   manifest_entries: list[dict[str, Any]],
                   diagnostics: list[str]) -> list[list[Any]]:
    """Resolve every catalogue row into the exact timeline cells.

    The ordered status branch table is applied here and shared by build and
    check, so the rendered page and the strict validation cannot diverge.
    """
    emit = diagnostics.append
    rows: list[list[Any]] = []
    sort_keys: list[tuple[int, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ident = str(entry.get("id", ""))
        pack_id = entry.get("pack_id") or ident
        profile_id = entry.get("profile_id")
        wave = entry.get("wave")
        recorded = entry.get("status")
        pack = packs.get(pack_id)
        is_listed = pack_id in listed
        pack_link = (f"platforms/{pack_id}.html" if is_listed else None)
        has_profile = (profile_id is None or not pack
                       or profile_id in (pack.get("profiles") or []))

        # A profile id must name a profile in a pack that already exists and
        # is meant to be available in wave 1 / as shipped.
        if profile_id is not None and pack is not None and not has_profile \
                and wave in ("shipped", "1"):
            emit(f"catalog {ident}: missing wave-1/shipped profile "
                 f"{profile_id!r} in pack {pack_id!r}")

        matched: list[str] = []
        for manifest in manifest_entries:
            slug = manifest.get("slug")
            if not isinstance(slug, str) or slug not in resolved:
                continue
            if manifest.get("target_id") != pack_id:
                continue
            if manifest.get("profile_id") != profile_id:
                continue
            _source, plan, platform = resolved[slug]
            if _qa_qualifies(showcases_dir / slug, plan, platform):
                matched.append(slug)

        if pack is not None and is_listed and matched:
            status = "Shipped"
        elif pack is not None and is_listed and has_profile:
            status = "Listed pack; showcase/QA not evidenced"
        elif recorded == "blocked":
            status = "Planned/unlisted"
        elif wave in ("1", "2", "3", "stretch"):
            status = f"Planned (wave {wave})"
        else:
            status = "Planned/unlisted"

        if recorded == "shipped" and status != "Shipped":
            emit(f"catalog {ident}: stale catalog status 'shipped' "
                 f"(rendered {status!r})")
        if recorded == "listed" and not (pack is not None and is_listed and has_profile):
            emit(f"catalog {ident}: stale catalog status 'listed' "
                 f"(pack {pack_id!r} not listed or profile missing)")

        links: list[str] = []
        if status == "Shipped":
            if pack_link:
                links.append(f'<a href="{_esc(pack_link)}">Pack page</a>')
            for slug in matched:
                if slug in cards:
                    links.append(f'<a href="cards/{_esc(slug)}.html">Help card</a>')
        elif status.startswith("Planned (wave") and pack_link and profile_id is not None \
                and not has_profile:
            links.append(f'<a href="{_esc(pack_link)}">Pack page</a>')
        elif status == "Listed pack; showcase/QA not evidenced" and pack_link:
            links.append(f'<a href="{_esc(pack_link)}">Pack page</a>')
            for manifest in manifest_entries:
                slug = manifest.get("slug")
                if isinstance(slug, str) and slug in cards \
                        and manifest.get("target_id") == pack_id \
                        and manifest.get("profile_id") == profile_id:
                    links.append(f'<a href="cards/{_esc(slug)}.html">Help card</a>')

        year = entry.get("year")
        label = entry.get("year_label") or str(year)
        target_label = ident if profile_id is None else f"{ident} ({profile_id})"
        rows.append([label, target_label, entry.get("machine", ""),
                     entry.get("defining_limits", ""), status,
                     " ".join(links) if links else "—"])
        sort_keys.append((year if type(year) is int else 0, ident))
    rows = [row for _, row in sorted(zip(sort_keys, rows), key=lambda item: item[0])]
    return rows


def _timeline_page(rows: list[list[Any]]) -> str:
    caveat = ("<p class=\"muted\">Status reflects static recorded build and QA "
              "evidence in this repository; it is not a live verification run. "
              "Planned rows describe roadmap intent, not shipped artifacts.</p>")
    nav = ('<p><a href="../index.html">Showcase Hub</a> · '
           '<a href="index.html">Wiki index</a></p>')
    headers = ["Year", "Target / Pack", "Machine", "Defining Limits", "Status", "Links"]
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{_esc(cell)}</td>" for cell in row[:5])
        + f"<td>{row[5]}</td></tr>" for row in rows
    )
    table = f'<table class="ctrl-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
    return _page_shell("Platform timeline", '<h1>Platform timeline</h1>' + caveat + nav + table,
                       depth="index")


def _guide_page(name: str, title: str) -> str:
    try:
        text = (_WIKI_DOC_DIR / name).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        text = f"Cannot read guide: {exc}"
    nav = ('<p><a href="../index.html">Showcase Hub</a> · '
           '<a href="index.html">Wiki index</a></p>')
    return _page_shell(title, nav + render_markdown(text), depth="index")


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_MAIN_RE = re.compile(r"<main\b[^>]*>(.*?)</main>", re.I | re.S)
_BODY_RE = re.compile(r"<body\b[^>]*>(.*?)</body>", re.I | re.S)
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _search_plain_text(page: str) -> str:
    """Flatten a generated page to searchable plain text."""
    match = _MAIN_RE.search(page) or _BODY_RE.search(page)
    body = match.group(1) if match else page
    body = _SCRIPT_STYLE_RE.sub(" ", body)
    body = _TAG_RE.sub(" ", body)
    return " ".join(html.unescape(body).split())


def _search_identity(url: str, packs: list[Path], cards: list[str],
                     deaths: tuple[tuple[str, str], ...] = FEATURE_DEATH_PAGES
                     ) -> tuple[str, str, str] | None:
    """Return (kind, id, slug-ish extra) for an emitted search page, or None."""
    if url.startswith("wiki/platforms/") and url.endswith(".html"):
        name = url[len("wiki/platforms/"):-len(".html")]
        if any(pack.name == name for pack in packs):
            return "platform", f"platform:{name}", name
    if url.startswith("wiki/cards/") and url.endswith(".html"):
        slug = url[len("wiki/cards/"):-len(".html")]
        if slug in cards:
            return "card", f"card:{slug}", slug
    if url.startswith("wiki/deaths/") and url.endswith(".html"):
        slug = url[len("wiki/deaths/"):-len(".html")]
        for feature, title in deaths:
            if feature == slug:
                return "death", f"death:{slug}", title
    if url == "wiki/matrix.html":
        return "matrix", "matrix:matrix", "matrix"
    for guide in ("add-target", "glossary", "timeline"):
        if url == f"wiki/{guide}.html":
            return "guide", f"guide:{guide}", guide
    return None


def _search_keywords(ident: str, title: str, extras: list[str]) -> list[str]:
    words: set[str] = set()
    for value in [ident, title, *extras]:
        words.update(_TOKEN_RE.findall(value.lower()))
    return sorted(words)


def _expected_search_index(out: Path, packs: list[Path], cards: list[str],
                           entries: list[dict[str, Any]],
                           errors: list[str] | None = None
                           ) -> list[dict[str, Any]]:
    """Derive the exact index entries for all emitted content pages."""
    card_extras: dict[str, list[str]] = {}
    for entry in entries:
        slug = entry.get("slug")
        if not _safe_slug(slug):
            continue
        extras = []
        for key in ("target_id", "showcase_slug"):
            value = entry.get(key) or (slug if key == "showcase_slug" else None)
            if isinstance(value, str) and value:
                extras.append(value)
        card_extras[str(slug)] = extras
    result: list[dict[str, Any]] = []
    for url in sorted(_expected_routes(packs, cards)
                      - {"wiki/index.html", "wiki/search-index.json"}):
        identity = _search_identity(url, packs, cards)
        if identity is None:
            if errors is not None:
                errors.append(f"search index: no kind for {url}")
            continue
        kind, ident, extra = identity
        try:
            page = (out / url).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            if errors is not None:
                errors.append(f"search index: cannot read {url}: {exc}")
            continue
        title_match = _TITLE_RE.search(page)
        title = html.unescape(title_match.group(1).strip()) if title_match else ident
        text = _search_plain_text(page)
        extras = card_extras.get(extra, [extra]) if kind == "card" else [extra]
        result.append({
            "id": ident, "title": title, "kind": kind,
            "url": url[len("wiki/"):], "summary": text[:180],
            "keywords": _search_keywords(ident, title, extras), "text": text,
        })
    return result


def _check_search_index(out: Path, packs: list[Path], cards: list[str],
                        entries: list[dict[str, Any]], errors: list[str]) -> None:
    """Strictly validate the emitted search index against the emitted pages."""
    if not (out / "wiki-search.js").is_file():
        errors.append("missing site file wiki-search.js")
    if (out / "wiki" / "wiki-search.js").exists():
        errors.append("wiki/wiki-search.js must not exist (the script lives at site root)")
    try:
        index_page = (out / "wiki" / "index.html").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        errors.append(f"wiki/index.html unreadable: {exc}")
    else:
        if 'id="wiki-search"' not in index_page or 'data-index-url="search-index.json"' not in index_page:
            errors.append("wiki/index.html is missing the stage-5 search container")
        if '<script src="../wiki-search.js"></script>' not in index_page:
            errors.append("wiki/index.html is missing the wiki search script")
    path = out / "wiki" / "search-index.json"
    try:
        actual = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        errors.append(f"wiki/search-index.json unreadable: {exc}")
        return
    expected = _expected_search_index(out, packs, cards, entries, errors)
    if not isinstance(actual, list):
        errors.append("wiki/search-index.json must be a JSON array")
        return
    if len(actual) != len(expected):
        errors.append(
            f"wiki/search-index.json has {len(actual)} entries, expected {len(expected)}"
        )
    actual_by_id = {e.get("id"): e for e in actual if isinstance(e, dict)}
    expected_by_id = {e["id"]: e for e in expected}
    for ident in sorted(set(actual_by_id) | set(expected_by_id)):
        found, want = actual_by_id.get(ident), expected_by_id.get(ident)
        if found is None:
            errors.append(f"search index: missing entry {ident}")
            continue
        if want is None:
            errors.append(f"search index: unexpected entry {ident}")
            continue
        for key in ("id", "title", "kind", "url", "summary", "keywords", "text"):
            if found.get(key) != want[key]:
                errors.append(f"search index: {ident}.{key} disagrees with the emitted page")
        candidate = (out / "wiki" / str(found.get("url", ""))).resolve()
        if not candidate.is_relative_to((out / "wiki").resolve()) or not candidate.is_file():
            errors.append(f"search index: broken URL for {ident}: {found.get('url')}")


def _expected_routes(packs: list[Path], cards: list[str] | None = None) -> set[str]:
    routes = {"wiki/index.html"}
    routes |= {f"wiki/platforms/{pack.name}.html" for pack in packs}
    if WIKI_STAGE >= 2:
        routes |= {f"wiki/cards/{slug}.html" for slug in (cards or [])}
    if WIKI_STAGE >= 3:
        routes.add("wiki/matrix.html")
        routes |= {f"wiki/deaths/{slug}.html" for slug, _ in FEATURE_DEATH_PAGES}
    if WIKI_STAGE >= 4:
        routes |= {"wiki/add-target.html", "wiki/glossary.html", "wiki/timeline.html"}
    if WIKI_STAGE >= 5:
        routes.add("wiki/search-index.json")
    return routes


def build_wiki(out_dir: Path, targets_dir: Path | None = None,
               showcases_dir: Path | None = None, manifest: dict[str, Any] | None = None,
               *, catalog_path: Path | None = None) -> dict[str, list[str]]:
    """Rebuild only ``<out_dir>/wiki/`` and return relative pages and warnings.

    ``catalog_path`` overrides the roadmap catalogue used by the stage-4
    timeline and its strict status checks.
    """
    out = Path(out_dir)
    targets = Path(targets_dir) if targets_dir is not None else out.parent / "targets"
    showcases = Path(showcases_dir) if showcases_dir is not None else out.parent / "showcases"
    local_warnings: list[str] = []
    wiki_dir = out / "wiki"
    if wiki_dir.is_symlink() or (wiki_dir.exists() and not wiki_dir.is_dir()):
        raise ValueError(f"{wiki_dir} exists and is not a real directory")
    _within(out, wiki_dir, "wiki directory")
    if WIKI_STAGE < 2:  # pragma: no cover - stage gates keep this unreachable today
        local_warnings.append(f"wiki stage {WIKI_STAGE} is not fully implemented")
    if wiki_dir.is_dir():
        shutil.rmtree(wiki_dir)
    (wiki_dir / "platforms").mkdir(parents=True, exist_ok=True)
    (wiki_dir / "cards").mkdir(parents=True, exist_ok=True)
    if WIKI_STAGE >= 3:
        (wiki_dir / "deaths").mkdir(parents=True, exist_ok=True)

    packs: list[tuple[Path, str, dict[str, Any] | None, list[str], bool]] = []
    if targets.is_dir():
        for child in sorted(targets.iterdir()):
            if not child.is_dir() or not (child / "platform.yaml").is_file():
                continue
            if not _safe_slug(child.name):
                local_warnings.append(f"skipping target pack with unsafe id {child.name!r}")
                continue
            base, errors, unsafe = _pack_load(child, targets, local_warnings)
            local_warnings.extend(errors)
            packs.append((child, str((base or {}).get("name", child.name)), base, errors, unsafe))
    entries, manifest_doc = _manifest_showcases(out, manifest, targets, local_warnings)
    resolved = {slug: (source, plan, platform)
                for slug, source, plan, platform in _wiki_showcases(showcases, targets)}
    help_cards: list[tuple[str, dict[str, Any]]] = []
    card_slugs: list[str] = []
    backfilled = False
    for entry in entries:
        slug = entry.get("slug")
        if not _safe_slug(slug):
            continue
        slug = str(slug)
        showroom = showcases / slug
        if not showroom.is_dir():
            local_warnings.append(f"manifest showcase {slug!r} is not in {showcases}")
            continue
        errors = _showcase_containment_errors(showroom, targets)
        if errors:
            local_warnings.extend(errors)
            continue
        try:
            plan_check = load_yaml(showroom / "demake-plan.yaml")
            if str(entry.get("target_id")) != str(plan_check.get("target_id")):
                local_warnings.append(
                    f"{slug}: manifest target_id disagrees with demake-plan.yaml"
                )
            res = validate_demake(showroom, targets_dir=targets)
            local_warnings.extend(res.warnings)
            if not res.ok:
                local_warnings.extend(f"{slug}: {e}" for e in res.errors)
        except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError,
                yaml.YAMLError, OSError) as exc:
            local_warnings.append(f"{slug}: {exc}")
            continue
        resolved_entry = resolved.get(slug)
        if resolved_entry is None:
            local_warnings.append(f"{slug}: no resolved showcase for help card")
            continue
        _source, _plan, effective_platform = resolved_entry
        status, effective_profile = _help_card_profile_status(entry, effective_platform)
        if status == "disagree":
            local_warnings.append(
                f"{slug}: manifest profile_id {entry.get('profile_id')!r} disagrees "
                f"with effective platform profile {effective_profile!r}; skipping card"
            )
            continue
        if status == "legacy":
            entry["profile_id"] = effective_profile
            backfilled = True
            local_warnings.append(
                f"{slug}: legacy manifest entry missing profile_id "
                f"(backfilled {effective_profile!r}); still rendered"
            )
        card = build_help_card(_source, _plan, effective_platform)
        help_cards.append((slug, card))
        card_slugs.append(slug)
        (wiki_dir / "cards" / f"{slug}.html").write_text(
            render_help_card_html(card, showcase_slug=slug), encoding="utf-8"
        )

    if backfilled:
        # Persist the backfilled profile_id so the legacy manifest becomes a
        # strictly verifiable one instead of re-warning on every rebuild.
        (out / "manifest.json").write_text(
            json.dumps(manifest_doc, indent=2) + "\n", encoding="utf-8"
        )

    pages = [str(Path(p)) for p in _expected_routes([p[0] for p in packs], card_slugs)]
    for pack, _name, base, errors, unsafe in packs:
        (wiki_dir / "platforms" / f"{pack.name}.html").write_text(
            _pack_page(pack, base, errors, unsafe, targets, local_warnings), encoding="utf-8"
        )
    (wiki_dir / "index.html").write_text(
        _index_page([(p[0], p[1]) for p in packs], local_warnings, help_cards,
                    deaths=WIKI_STAGE >= 3),
        encoding="utf-8",
    )
    if WIKI_STAGE >= 3:
        (wiki_dir / "matrix.html").write_text(
            _matrix_page(resolved, entries, packs, local_warnings),
            encoding="utf-8",
        )
        for slug, title in FEATURE_DEATH_PAGES:
            (wiki_dir / "deaths" / f"{slug}.html").write_text(
                _death_page(slug, title), encoding="utf-8"
            )
    if WIKI_STAGE >= 4:
        (wiki_dir / "add-target.html").write_text(
            _guide_page("add-target.md", "Add a target"), encoding="utf-8"
        )
        (wiki_dir / "glossary.html").write_text(
            _guide_page("glossary.md", "Glossary"), encoding="utf-8"
        )
        try:
            catalog = _load_catalog(catalog_path) if _catalog_enabled(catalog_path, targets) else []
            local_warnings.extend(_catalog_problems(catalog))
            rows = _timeline_rows(
                catalog,
                {p[0].name: p[2] for p in packs if p[2] is not None},
                {p[0].name for p in packs
                 if is_pack_listed(p[0], targets_dir=targets)},
                set(card_slugs), showcases, resolved, entries, local_warnings,
            )
        except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
            local_warnings.append(f"catalog unavailable: {exc}")
            rows = []
        (wiki_dir / "timeline.html").write_text(_timeline_page(rows), encoding="utf-8")
    if WIKI_STAGE >= 5:
        search_entries = _expected_search_index(out, [p[0] for p in packs], card_slugs, entries)
        (wiki_dir / "search-index.json").write_text(
            json.dumps(search_entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    return {"pages": sorted(pages), "warnings": local_warnings}


_ATTR_RE = re.compile(
    r"""(?is)\b(?:href|src)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))"""
)
_SAFE_LINK_SCHEMES = frozenset({"http", "https", "mailto", "data"})


def _href_targets(text: str) -> list[str]:
    """Collect every local-or-unsafe href/src destination from generated HTML.

    Both quote styles, unquoted attributes and case-insensitive markup are
    handled: a check that misses one quoting style is not a check.
    """
    found: list[str] = []
    for match in _ATTR_RE.finditer(text):
        url = next((g for g in match.groups() if g is not None), "")
        url = url.strip()
        if not url or url.startswith("#"):
            continue
        parts = urlsplit(url)
        if parts.scheme.lower() in _SAFE_LINK_SCHEMES:
            continue
        found.append(url)
    return found


def _unsafe_link_target(target: str) -> bool:
    """True for absolute, scheme-based or backslash-separated link targets.

    Relative ``..`` segments are resolved by the caller: they are safe when
    they stay inside the output tree and unsafe when they escape it.
    """
    url = target.strip()
    parts = urlsplit(url)
    if parts.scheme or parts.netloc or url.startswith(("/", "\\")):
        return True
    decoded = unquote(parts.path)
    return decoded.startswith(("/", "\\")) or "\\" in decoded


def _check_links(out: Path, rel: str, path: Path, errors: list[str]) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        errors.append(f"{rel}: cannot read for link check: {exc}")
        return
    for target in _href_targets(text):
        if _unsafe_link_target(target):
            errors.append(f"{rel}: unsafe link target: {target}")
            continue
        decoded = unquote(urlsplit(target).path)
        candidate = (path.parent / decoded).resolve()
        if not candidate.is_relative_to(out.resolve()):
            errors.append(f"{rel}: link escapes output directory: {target}")
        elif not candidate.exists():
            errors.append(f"{rel}: dangling local link: {target}")


def check_wiki(out_dir: Path, targets_dir: Path | None = None,
               showcases_dir: Path | None = None, *,
               catalog_path: Path | None = None) -> list[str]:
    """Validate a complete generated site strictly for the current WIKI_STAGE.

    ``catalog_path`` overrides the roadmap catalogue used by the stage-4
    timeline and its strict status checks.
    """
    errors: list[str] = []
    out = Path(out_dir)
    targets = Path(targets_dir) if targets_dir is not None else out.parent / "targets"
    showcases = Path(showcases_dir) if showcases_dir is not None else out.parent / "showcases"
    for needed in ("index.html", "style.css", "manifest.json"):
        if not (out / needed).is_file():
            errors.append(f"missing site file {needed}")
    wiki_dir = out / "wiki"
    if (not wiki_dir.is_dir() or wiki_dir.is_symlink()
            or not wiki_dir.resolve().is_relative_to(out.resolve())
            or wiki_dir.resolve() == out.resolve()):
        errors.append("wiki directory missing, not a directory, or unsafe symlink")
        return errors

    packs: list[Path] = []
    pack_bases: dict[str, dict[str, Any]] = {}
    if targets.is_dir():
        for child in sorted(targets.iterdir()):
            if not child.is_dir() or not (child / "platform.yaml").is_file():
                continue
            if not _safe_slug(child.name):
                errors.append(f"unsafe target pack id {child.name!r}")
                continue
            packs.append(child)
            containment = pack_containment_errors(child, targets)
            errors.extend(containment)
            local: list[str] = []
            try:
                base, pack_errors, _unsafe = _pack_load(child, targets, local)
                errors.extend(pack_errors)
                if base is None:
                    errors.append(f"{child.name}: no valid platform input")
                else:
                    pack_bases[child.name] = base
            except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError,
                    yaml.YAMLError, OSError) as exc:
                errors.append(f"{child.name}: {exc}")
            sources = child / "SOURCES.md"
            if not sources.is_file():
                errors.append(f"{child.name}: missing SOURCES.md")
            else:
                try:
                    text = sources.read_text(encoding="utf-8")
                    if not text.strip() or not any(
                        line.lstrip().startswith("- ") for line in text.splitlines()
                    ):
                        errors.append(f"{child.name}: SOURCES.md needs at least one '- ' citation")
                except (OSError, UnicodeError) as exc:
                    errors.append(f"{child.name}: cannot read SOURCES.md: {exc}")

    expected_showcases_tuples = _wiki_showcases(showcases, targets)
    expected_showcases = [slug for slug, *_ in expected_showcases_tuples]
    resolved_ir = {slug: (source, plan, platform)
                   for slug, source, plan, platform in expected_showcases_tuples}

    try:
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        errors.append(f"manifest.json unreadable: {exc}")
        manifest = {}
    if not isinstance(manifest, dict) or not isinstance(manifest.get("showcases"), list):
        errors.append("manifest.json must have a showcases list")
        listed: list[str] = []
        manifest_entries: list[dict[str, Any]] = []
    else:
        listed = [e.get("slug") if isinstance(e, dict) else None
                  for e in manifest["showcases"]]
        manifest_entries = [e for e in manifest["showcases"] if isinstance(e, dict)]
    if len(listed) != len(set(listed)):
        errors.append("manifest.json has duplicate showcase slugs")
    if listed != expected_showcases:
        errors.append(
            f"manifest showcase order/set {listed} != generated {expected_showcases}"
        )

    # The manifest is the single authority for which cards exist. Derive the
    # expected card routes with the same profile policy build_wiki applies, so
    # a site a build produces is exactly the site this check expects.
    expected_card_slugs: list[str] = []
    if WIKI_STAGE >= 2:
        for entry in manifest_entries:
            slug = entry.get("slug")
            if not _safe_slug(slug):
                continue
            ir = resolved_ir.get(str(slug))
            if ir is None:
                continue
            _source, _plan, effective_platform = ir
            if _help_card_profile_status(entry, effective_platform)[0] == "ok":
                expected_card_slugs.append(str(slug))
    expected = _expected_routes(packs, expected_card_slugs)
    actual: set[str] = set()
    for path in wiki_dir.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(out).as_posix()
        if path.is_symlink() or not path.resolve().is_relative_to(wiki_dir.resolve()):
            errors.append(f"unsafe symlink in wiki: {rel}")
            continue
        actual.add(rel)
    for rel in sorted(expected - actual):
        errors.append(f"missing wiki page {rel}")
    for rel in sorted(actual - expected):
        errors.append(f"unexpected wiki page {rel}")

    if WIKI_STAGE >= 2:
        for entry in manifest_entries:
            slug = entry.get("slug")
            if not _safe_slug(slug):
                continue
            slug = str(slug)
            ir = resolved_ir.get(slug)
            if ir is None:
                continue
            _source, plan, effective_platform = ir
            for url_key in ("rom_url", "contact_sheet_url"):
                url = entry.get(url_key)
                if url is None and url_key == "contact_sheet_url":
                    continue
                if not isinstance(url, str) or not url:
                    errors.append(f"{slug}: {url_key} is not a non-empty string")
                    continue
                try:
                    path = _join_inside(out, url, f"{slug} {url_key}")
                except ValueError as exc:
                    errors.append(str(exc))
                    continue
                if not path.is_file():
                    errors.append(f"{slug}: {url_key} is not a file: {url}")
            status, effective_profile = _help_card_profile_status(entry, effective_platform)
            if status == "legacy":
                errors.append(f"{slug}: legacy manifest entry missing profile_id")
                continue
            if status == "disagree":
                errors.append(
                    f"{slug}: manifest profile_id {entry.get('profile_id')!r} != "
                    f"effective platform profile {effective_profile!r}"
                )
                continue
            expected_url = f"wiki/cards/{slug}.html"
            if entry.get("help_cards_url") != expected_url:
                errors.append(f"{slug}: help_cards_url != {expected_url}")
            card = entry.get("help_card")
            expected_card = build_help_card(_source, plan, effective_platform)
            if not isinstance(card, dict):
                errors.append(f"{slug}: help_card is not an object")
            else:
                for problem in validate_schema(card, "help-card", f"{slug} help_card"):
                    errors.append(problem)
                if card != expected_card:
                    errors.append(f"{slug}: help_card disagrees with showcase content")
            if not (wiki_dir / "cards" / f"{slug}.html").is_file():
                errors.append(f"missing wiki page wiki/cards/{slug}.html")

    if WIKI_STAGE >= 4 and _catalog_enabled(catalog_path, targets):
        try:
            catalog = _load_catalog(catalog_path)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            errors.append(str(exc))
            catalog = []
        errors.extend(_catalog_problems(catalog))
        _timeline_rows(
            catalog, pack_bases,
            {p.name for p in packs if is_pack_listed(p, targets_dir=targets)},
            set(expected_card_slugs), showcases, resolved_ir, manifest_entries, errors,
        )

    if WIKI_STAGE >= 5:
        _check_search_index(out, packs, expected_card_slugs, manifest_entries, errors)

    for rel in sorted(actual):
        _check_links(out, rel, out / rel, errors)
    for rel in ("index.html", "style.css", "manifest.json"):
        path = out / rel
        if path.is_file() and rel not in actual:
            _check_links(out, rel, path, errors)
    return errors
