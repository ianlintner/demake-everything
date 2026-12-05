"""Command-line interface for Demake Everything (`python3 -m dmk`)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from dmk.adapters.emu_qa import run_emu_qa
from dmk.cutsheet import render_cutsheet
from dmk.validator import (TARGETS_DIR, load_target_platform, load_yaml,
                           validate_demake, verify_gb_rom,
                           verify_snes_rom)
from dmk.web import build_web_showcase


def cmd_targets(_args: argparse.Namespace) -> int:
    for path in sorted(TARGETS_DIR.glob("*/platform.yaml")):
        plat = load_yaml(path)
        print(f"{plat['id']:12s}  {plat['name']} ({plat['era']}) — {plat['toolchain']['name']}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    showcase = Path(args.showcase).resolve()
    res = validate_demake(showcase)
    if args.json:
        print(json.dumps({"ok": res.ok, "errors": res.errors, "warnings": res.warnings, "summary": res.summary}, indent=2))
    else:
        if res.ok:
            s = res.summary
            d = s["dispositions"]
            print(
                f"PASS: {s['title']} ({s['source']} -> {s['target']}) | "
                f"{s['feature_count']} features: {d['keep']} keep, {d['compress']} compress, "
                f"{d['substitute']} substitute, {d['drop']} drop | {s['screens']} screens"
            )
        else:
            print(f"FAIL: {showcase}")
            for err in res.errors:
                print(f"  ERROR: {err}")
        for warn in res.warnings:
            print(f"  WARN:  {warn}")
    return 0 if res.ok else 1


def cmd_cutsheet(args: argparse.Namespace) -> int:
    showcase = Path(args.showcase).resolve()
    res = validate_demake(showcase)
    if not res.ok:
        for err in res.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    md = render_cutsheet(showcase)
    out_path = Path(args.output).resolve() if args.output else showcase / "CUTSHEET.md"
    out_path.write_text(md, encoding="utf-8")
    print(f"Wrote {out_path}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    showcase = Path(args.showcase).resolve()
    res = validate_demake(showcase)
    if not res.ok:
        for err in res.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    plan = load_yaml(showcase / "demake-plan.yaml")
    plat_path, platform = load_target_platform(plan["target_id"])
    build_script = plat_path.parent / platform["toolchain"]["build_script"]
    rom_path = showcase / plan["artifact"]["rom_path"]
    rom_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = ["bash", str(build_script), str(showcase / "src"), str(rom_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr.rstrip(), file=sys.stderr)
        return proc.returncode

    if plan["target_id"] == "gameboy":
        rom_errs = verify_gb_rom(rom_path, plan["artifact"]["max_rom_kb"])
        if rom_errs:
            for err in rom_errs:
                print(f"ROM CHECK ERROR: {err}", file=sys.stderr)
            return 1
        size_kb = rom_path.stat().st_size / 1024.0
        print(f"BUILD OK: {rom_path} ({size_kb:.1f} KB, DMG header & checksums verified)")
    elif plan["target_id"] == "snes":
        rom_errs = verify_snes_rom(rom_path, plan["artifact"]["max_rom_kb"])
        if rom_errs:
            for err in rom_errs:
                print(f"ROM CHECK ERROR: {err}", file=sys.stderr)
            return 1
        size_kb = rom_path.stat().st_size / 1024.0
        print(f"BUILD OK: {rom_path} ({size_kb:.1f} KB, LoROM header & checksum verified)")
    else:
        print(f"BUILD OK: {rom_path}")
    return 0


def cmd_qa(args: argparse.Namespace) -> int:
    showcase = Path(args.showcase).resolve()
    res = validate_demake(showcase)
    if not res.ok:
        for err in res.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    plan = load_yaml(showcase / "demake-plan.yaml")
    _, platform = load_target_platform(plan["target_id"])
    rom_path = showcase / plan["artifact"]["rom_path"]
    if not rom_path.is_file():
        print(f"ERROR: Built artifact not found at {rom_path}. Run `dmk build` first.", file=sys.stderr)
        return 1

    adapter = platform["emulator"]["adapter"]
    if adapter != "emu_qa":
        print(f"ERROR: Unsupported emulator adapter '{adapter}'", file=sys.stderr)
        return 2

    qa_dir = showcase / "qa"
    report = run_emu_qa(rom_path, plan["qa_script"], qa_dir, record_mp4=args.mp4)
    verdict = "PASS" if report.get("ok") else "FAIL"
    print(
        f"QA {verdict}: run={report.get('run_id')} frames={report.get('frame_count')} "
        f"non_blank={report.get('any_non_blank')} motion={report.get('any_motion')} "
        f"asserts_ok={report.get('all_asserts_ok')}"
    )
    if report.get("local_contact_sheet"):
        print(f"Contact sheet: {report['local_contact_sheet']}")
    print(f"Report: {report['local_report']}")
    return 0 if report.get("ok") else 1


def cmd_web(args: argparse.Namespace) -> int:
    out_dir = Path(args.output).resolve()
    manifest = build_web_showcase(out_dir)
    names = ", ".join(s["title"] for s in manifest["showcases"])
    print(f"WEB OK: {out_dir} ({len(manifest['showcases'])} showcases: {names})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dmk", description="Demake Everything CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_targets = sub.add_parser("targets", help="List available retro Target Packs")
    p_targets.set_defaults(func=cmd_targets)

    p_check = sub.add_parser("check", help="Validate source-spec, platform rules, and demake-plan")
    p_check.add_argument("showcase", help="Path to showcase directory")
    p_check.add_argument("--json", action="store_true", help="Emit JSON result")
    p_check.set_defaults(func=cmd_check)

    p_cut = sub.add_parser("cutsheet", help="Render CUTSHEET.md from validated demake-plan")
    p_cut.add_argument("showcase", help="Path to showcase directory")
    p_cut.add_argument("-o", "--output", help="Optional output markdown path")
    p_cut.set_defaults(func=cmd_cutsheet)

    p_build = sub.add_parser("build", help="Build retro artifact via Target Pack toolchain")
    p_build.add_argument("showcase", help="Path to showcase directory")
    p_build.set_defaults(func=cmd_build)

    p_qa = sub.add_parser("qa", help="Run headless emulator QA and capture contact sheet")
    p_qa.add_argument("showcase", help="Path to showcase directory")
    p_qa.add_argument("--mp4", action="store_true", help="Also record MP4 video")
    p_qa.set_defaults(func=cmd_qa)

    p_web = sub.add_parser("web", help="Build playable static Game Boy web showcase bundle")
    p_web.add_argument("-o", "--output", default="site", help="Output directory (default: site)")
    p_web.set_defaults(func=cmd_web)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
