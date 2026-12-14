"""Static playable web showcase generator for Demake Everything (`dmk web`)."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

from dmk.rules.artifacts import first_rom
from dmk.validator import REPO_ROOT, load_showcase_ir, validate_demake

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


def _collect_showcase_entry(showcase_dir: Path, out_dir: Path,
                            targets_dir: Path | None = None) -> dict[str, Any] | None:
    res = validate_demake(showcase_dir, targets_dir=targets_dir)
    if not res.ok:
        raise ValueError(f"Showcase {showcase_dir.name} failed validation: {'; '.join(res.errors)}")

    source, plan, platform = load_showcase_ir(showcase_dir, targets_dir=targets_dir)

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

    qa_summary: dict[str, Any] | None = None
    qa_report_path = showcase_dir / "qa" / "qa-report.json"
    if qa_report_path.is_file():
        raw_qa = json.loads(qa_report_path.read_text(encoding="utf-8"))
        qa_summary = {
            "ok": bool(raw_qa.get("ok", False)),
            "frame_count": int(raw_qa.get("frame_count", 0)),
            "any_non_blank": bool(raw_qa.get("any_non_blank", False)),
            "any_motion": bool(raw_qa.get("any_motion", False)),
            "all_asserts_ok": bool(raw_qa.get("all_asserts_ok", False)),
        }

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

    return {
        "slug": slug,
        "id": plan["id"],
        "title": plan["title"],
        "target_id": plan["target_id"],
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
        "rom_bytes": rom_src.stat().st_size,
        "max_rom_kb": rom_artifact.get("budget", {}).get("max_kb", 0),
        "hardware": platform["hardware"],
        "display": platform["display"],
        "controls": plan["controls"],
        "screens": plan["screens"],
        "summary": res.summary,
        "dispositions": dispositions,
        "contact_sheet_url": contact_sheet_rel,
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
) -> dict[str, Any]:
    """Assemble a self-contained static web showcase bundle in `out_dir`."""
    src_web = web_src_dir or WEB_SRC_DIR
    src_showcases = showcases_dir or SHOWCASES_DIR

    missing = [n for n in REQUIRED_VENDOR_FILES if not (src_web / "vendor" / n).is_file()]
    if missing:
        raise ValueError(f"vendored LakeSnes files missing from {src_web / 'vendor'}: {', '.join(missing)}")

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
    for candidate in sorted(src_showcases.iterdir()):
        if not candidate.is_dir():
            continue
        if not (candidate / "demake-plan.yaml").is_file():
            continue
        listed, reason = _target_listing(candidate, targets_dir)
        if not listed:
            print(f"WARNING: skipping showcase {candidate.name}: its target pack is unlisted ({reason})",
                  file=sys.stderr)
            continue
        entry = _collect_showcase_entry(candidate, out_dir, targets_dir=targets_dir)
        if entry is not None:
            entries.append(entry)

    # Put playable game showcase first when present for immediate fun
    order = {"blockcraft-gb": 0, "blockcraft-snes": 1}
    entries.sort(key=lambda e: (order.get(e["slug"], 9), e["slug"]))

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
    return manifest
