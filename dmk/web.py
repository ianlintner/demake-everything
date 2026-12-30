"""Static playable web showcase generator for Demake Everything (`dmk web`)."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any, Mapping

import yaml

from dmk.helpcards import build_help_card
from dmk.rules.artifacts import first_rom
from dmk.validator import REPO_ROOT, load_showcase_ir, load_yaml, validate_demake
from dmk.wiki import (_showcase_containment_errors, _showcase_sort_key,
                      build_wiki, pack_containment_errors, parse_qa_report)
from dmk.conformance import pack_status

WEB_SRC_DIR = REPO_ROOT / "web"
# Vendored emulator cores that every generated site must carry.
REQUIRED_VENDOR_FILES = (
    "lakesnes.js",
    "lakesnes.wasm",
    "LICENSE.lakesnes",
    "lakesnes.build.json",
)
# Local build scratch that must never be published.
IGNORED_NAMES = shutil.ignore_patterns(".scratch", ".worktrees", "__pycache__", ".DS_Store")
SHOWCASES_DIR = REPO_ROOT / "showcases"
# Which hub player runs a target's ROM in the browser; any other target gets
# "none" (download + QA clip stage, no emulator).
TARGET_PLAYERS = {"gameboy": "binjgb", "gbc": "binjgb", "snes": "lakesnes"}
HANDHELD_TARGETS = frozenset({"gameboy", "gbc", "gamegear"})
TUBE_TV_TARGETS = frozenset({"snes", "nes", "sms", "genesis"})
PIXEL_PARADIGMS = frozenset({"tilemap", "bitmap", "window_gui"})


def compute_display_policy(platform: Mapping[str, Any],
                           target_id: str | None = None) -> dict[str, Any]:
    """Deterministic display-policy hint for the web hub's display stage.

    Emits exactly six keys: ``shell``, ``allow_zoom``, ``native_width``,
    ``native_height``, ``default_scale`` and ``max_integer_scale``.

    ``default_scale`` is only a *hint* about a conventional starting size for
    this target. The hub ignores it: Auto is the initial page preference
    (``zoomPref`` starts as ``"auto"``), and a fresh selection therefore
    starts in Auto, which fits the live container at the current DPR.
    (Measured 2x at DPR 1 on a desktop is not a 2x preference.) A manual
    numeric preference is not reset on each cartridge selection: a compatible
    value carries from one player to the next (e.g. an explicit 1x chosen
    for GB is still 1x for SNES), and it is only reset to Auto when the
    next target locks zoom or its ``max_integer_scale`` is lower than the
    chosen value. A host that honours the hint may use it to seed an
    initial preference, but the manifest must never be read as an
    instruction to force that scale.

    ``allow_zoom`` gates the zoom control; when false, ``max_integer_scale``
    is 1 and ``default_scale`` is 1. Otherwise ``max_integer_scale`` caps the
    zoom cycle's CSS steps.

    Zoom rendering is integer device-pixel scaling: a request for N CSS
    steps at DPR ``d`` draws ``max(1, floor(N * d))`` whole device pixels
    per native pixel, so for an explicit 1x selection rect * actual DPR ~=
    native * max(1, floor(DPR)) per axis. The one-device-pixel floor
    matters below DPR 1: ``floor(1 * 0.9)`` is 0, so the floor keeps the
    smallest drawable step at one whole device pixel (native * 1 device
    pixels), which CSS-wise exceeds the nominal native size -- e.g. a
    256x224 picture at DPR 0.9 occupies ~284.44x248.89 CSS px. That is an
    intentional exception to any CSS-only size limit, not a bug: the
    alternative would draw a fractional device pixel. The floor only
    applies when the host fits it; a host narrower than the picture
    takes the responsive fit (width 100%, aspect preserved) instead.
    There is a third, intermediate path below DPR 1: when the host is at
    least the nominal native CSS width but narrower than the floored
    CSS size (native width / DPR -- e.g. a 166px host for 160px GB at
    DPR 0.9, or 260px for 256px SNES), the renderer still requests one
    device pixel per native pixel and takes the explicit-pixel branch
    (not ``width: 100%``), but the host's ``max-width: 100%`` clamps the
    measured rect to the host, preserving aspect. So the measured CSS
    size is the host width on that path, not the requested floored
    size. DPR >= 1 limits are unchanged: the cap is the largest whole
    device-pixel multiple that fits the host and respects
    ``max_integer_scale``.
    """
    resolved_target_id = str(target_id if target_id is not None else platform.get("id", ""))
    display = platform.get("display") or {}
    ui_paradigm = str(display.get("ui_paradigm", ""))
    native_width = int(display.get("width") or 0)
    native_height = int(display.get("height") or 0)
    shell = "handheld" if resolved_target_id in HANDHELD_TARGETS else (
        "tube_tv" if resolved_target_id in TUBE_TV_TARGETS else "standard"
    )
    allow_zoom = bool(
        ui_paradigm in PIXEL_PARADIGMS
        and 0 < native_width <= 320
        and 0 < native_height <= 240
    )
    default_scale = 2 if (allow_zoom and native_width <= 256) else 1
    max_integer_scale = (
        (4 if native_width <= 160 else 3 if native_width <= 256 else 2)
        if allow_zoom else 1
    )
    return {
        "shell": shell,
        "allow_zoom": allow_zoom,
        "native_width": native_width,
        "native_height": native_height,
        "default_scale": default_scale,
        "max_integer_scale": max_integer_scale,
    }


def _collect_showcase_entry(showcase_dir: Path, out_dir: Path,
                            targets_dir: Path | None = None,
                            warnings: list[str] | None = None) -> dict[str, Any] | None:
    res = validate_demake(showcase_dir, targets_dir=targets_dir)
    if warnings is not None:
        warnings.extend(res.warnings)
    if not res.ok:
        raise ValueError(f"Showcase {showcase_dir.name} failed validation: {'; '.join(res.errors)}")

    source, plan, platform = load_showcase_ir(showcase_dir, targets_dir=targets_dir,
                                              warnings=warnings)

    rom_artifact = first_rom(plan["artifacts"])
    if rom_artifact is None:
        return None
    # load_showcase_ir merges the plan's effective profile, so expand the
    # templated artifact path the same way build does (review, PR #9).
    profile_id = platform.get("profile")
    raw_path = rom_artifact["path"]
    rom_src = showcase_dir / (raw_path.replace("{profile}", profile_id)
                              if profile_id else raw_path)
    if not rom_src.is_file():
        return None

    slug = showcase_dir.name
    max_rom_kb = rom_artifact.get("budget", {}).get("max_kb")
    if max_rom_kb is None:
        max_rom_kb = next(
            (a.get("limits", {}).get("max_kb", 0) for a in platform.get("artifacts", [])
             if a.get("kind") == "rom" and a.get("format") == rom_artifact.get("format")),
            0,
        )
    rom_rel = f"roms/{slug}/{rom_src.name}"
    rom_dst = out_dir / rom_rel
    rom_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(rom_src, rom_dst)

    contact_sheet_rel: str | None = None
    qa_sheet = showcase_dir / "qa" / "qa-contact-sheet.png"
    if qa_sheet.is_file():
        contact_sheet_rel = f"qa/{slug}/qa-contact-sheet.png"
        qa_dst = out_dir / contact_sheet_rel
        qa_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(qa_sheet, qa_dst)

    clip_rel: str | None = None
    qa_clip = showcase_dir / "qa" / "qa-clip.mp4"
    if qa_clip.is_file():
        clip_rel = f"qa/{slug}/qa-clip.mp4"
        clip_dst = out_dir / clip_rel
        clip_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(qa_clip, clip_dst)

    qa_summary: dict[str, Any] | None = None
    qa_report_path = showcase_dir / "qa" / "qa-report.json"
    if qa_report_path.is_file():
        qa_summary = parse_qa_report(qa_report_path)

    features_by_id = {f["id"]: f for f in source["features"]}
    dispositions = []
    for disp in plan["dispositions"]:
        feat = features_by_id[disp["feature_id"]]
        dispositions.append(
            {
                "feature_id": disp["feature_id"],
                "feature_name": feat["name"],
                "priority": feat["priority"],
                "requires": feat["requires"],
                "action": disp["action"],
                "era_replacement": disp.get("era_replacement", ""),
                "rationale": disp["rationale"],
            }
        )

    display = platform.get("display") or {}
    return {
        "slug": slug,
        "profile_id": platform.get("profile"),
        "help_card": build_help_card(source, plan, platform),
        "help_cards_url": f"wiki/cards/{slug}.html",
        "id": plan["id"],
        "title": plan["title"],
        "target_id": plan["target_id"],
        "player": TARGET_PLAYERS.get(plan["target_id"], "none"),
        "target_name": platform["name"],
        "target_era": platform["era"],
        "source_name": source["name"],
        "source_kind": source["kind"],
        "source_ref": source["source"]["ref"],
        "pitch": source["essence"]["pitch"],
        "core_loop": source["essence"]["core_loop"],
        "visual_identity": source["essence"]["visual_identity"],
        "rom_url": rom_rel,
        "rom_filename": rom_src.name,
        "rom_ext": rom_src.suffix,
        "rom_bytes": rom_src.stat().st_size,
        "max_rom_kb": max_rom_kb,
        "hardware": platform["hardware"],
        "display": display,
        "display_policy": compute_display_policy(platform, target_id=str(plan["target_id"])),
        "controls": plan["controls"],
        "screens": plan["screens"],
        "summary": res.summary,
        "dispositions": dispositions,
        "contact_sheet_url": contact_sheet_rel,
        "clip_url": clip_rel,
        "qa": qa_summary,
    }


def _target_listing(showcase_dir: Path, targets_dir: Path | None) -> tuple[bool, str]:
    """Apply the conformance listing rule to the pack a showcase targets (SPEC-V2 section 5)."""
    from dmk.conformance import pack_status
    from dmk.validator import TARGETS_DIR, load_yaml

    plan = load_yaml(showcase_dir / "demake-plan.yaml")
    pack = (targets_dir or TARGETS_DIR) / str(plan.get("target_id"))
    if not (pack / "platform.yaml").is_file():
        return True, ""  # a missing pack is reported by validation, not hidden here
    return pack_status(pack)


def build_web_showcase(
    out_dir: Path,
    showcases_dir: Path | None = None,
    web_src_dir: Path | None = None,
    targets_dir: Path | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Assemble a self-contained static web showcase bundle in `out_dir`."""
    src_web = web_src_dir or WEB_SRC_DIR
    src_showcases = showcases_dir or SHOWCASES_DIR
    targets = Path(targets_dir) if targets_dir is not None else REPO_ROOT / "targets"

    missing = [n for n in REQUIRED_VENDOR_FILES if not (src_web / "vendor" / n).is_file()]
    if missing:
        raise ValueError(f"vendored LakeSnes files missing from {src_web / 'vendor'}: {', '.join(missing)}")

    # Fail closed before any listing or IR read follows pack-owned paths.
    for candidate in sorted(src_showcases.iterdir()):
        if not candidate.is_dir() or not (candidate / "demake-plan.yaml").is_file():
            continue
        unsafe = _showcase_containment_errors(candidate, targets)
        if unsafe:
            raise ValueError(f"showcase {candidate.name}: {unsafe[0]}")
        try:
            plan = load_yaml(candidate / "demake-plan.yaml")
        except (OSError, ValueError, yaml.YAMLError) as exc:
            raise ValueError(f"showcase {candidate.name}: cannot read plan: {exc}") from exc
        target_id = str(plan.get("target_id", ""))
        if not target_id:
            continue
        pack = targets / target_id
        if pack_containment_errors(pack, targets):
            raise ValueError(f"target pack {target_id}: unsafe path reference")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Copy static web shell & vendored MIT cores (binjgb, LakeSnes), skipping local scratch
    for item in src_web.iterdir():
        if item.name in (".scratch", ".worktrees", "__pycache__", ".DS_Store"):
            continue
        dst = out_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dst, ignore=IGNORED_NAMES)
        else:
            shutil.copy2(item, dst)

    entries: list[dict[str, Any]] = []
    if (src_web / "mesh").is_dir():
        from dmk.mesh import write_mesh_demo_bundle
        write_mesh_demo_bundle(out_dir / "mesh" / "demos")
    for candidate in sorted(src_showcases.iterdir()):
        if not candidate.is_dir():
            continue
        if not (candidate / "demake-plan.yaml").is_file():
            continue
        listed, reason = _target_listing(candidate, targets)
        if not listed:
            print(f"WARNING: skipping showcase {candidate.name}: its target pack is unlisted ({reason})",
                  file=sys.stderr)
            continue
        entry = _collect_showcase_entry(candidate, out_dir, targets_dir=targets,
                                        warnings=warnings)
        if entry is not None:
            entries.append(entry)

    # Put playable game showcase first when present for immediate fun
    # Hub tab order (shared with the wiki): blockcraft-gb, -gbc, -snes, -nes, then alphabetical.
    entries.sort(key=lambda e: _showcase_sort_key(e["slug"]))

    manifest = {
        "generator": "demake-everything",
        "version": "0.1.0",
        "showcases": entries,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    # Prevent GitHub Pages Jekyll processing
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    wiki_warnings = build_wiki(out_dir, targets_dir=targets, showcases_dir=src_showcases,
                               manifest=manifest)["warnings"]
    unseen: list[str] = []
    for item in [*wiki_warnings, *(warnings or [])]:
        if item not in unseen:
            unseen.append(item)
    if warnings is not None:
        warnings[:] = unseen
    else:
        for item in unseen:
            print(f"WARNING: {item}", file=sys.stderr)
    return manifest
