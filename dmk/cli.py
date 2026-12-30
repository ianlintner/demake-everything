"""Command-line interface for Demake Everything (`python3 -m dmk`)."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

from dmk.adapters.emu_qa import run_emu_qa
from dmk.adapters.terminal import TerminalUnavailable, run_terminal, shared_root
from dmk.cutsheet import render_cutsheet
from dmk.doctor import doctor
from dmk.paths import confined, confined_tree
from dmk.rules.artifacts import first_rom, merged_budget
from dmk.validator import (load_showcase_ir, load_target_platform,
                           load_yaml, validate_demake)
from dmk import validator as validator_module
from dmk.verifiers import get_verifier
from dmk.web import build_web_showcase
from dmk.wiki import build_wiki, check_wiki

# Backwards-compatible alias; command code reads validator.TARGETS_DIR via
# targets_root() so custom target roots work without patching this name.
TARGETS_DIR = validator_module.TARGETS_DIR


def targets_root(args: argparse.Namespace | None = None) -> Path:
    """Target packs root: explicit --targets-dir, else the validator's seam."""
    value = getattr(args, "targets_dir", None) if args is not None else None
    return Path(value).resolve() if value else validator_module.TARGETS_DIR


def cmd_targets(args: argparse.Namespace) -> int:
    from dmk.conformance import pack_status

    show_all = getattr(args, "all", False)
    for path in sorted(targets_root(args).glob("*/platform.yaml")):
        try:
            confined_tree(path.parent)  # before anything in the pack is read or shown
        except ValueError as exc:
            if show_all:
                print(f"{path.parent.name:12s}  [unlisted: {exc}]")
            continue
        plat = load_yaml(path)
        listed, reason = pack_status(path.parent)
        if not listed and not show_all:
            continue
        status = f"  [{'conformant' if listed else 'unlisted: ' + reason}]" if show_all else ""
        print(f"{plat['id']:12s}  {plat['name']} ({plat['era']}) — {plat['toolchain']['name']}{status}")
        for pid in plat.get("profiles", []):
            profile_path = path.parent / "profiles" / f"{pid}.yaml"
            try:
                confined(profile_path, path.parent)
            except ValueError as exc:
                print(f"    {pid:16s} ({exc})")
                continue
            if profile_path.is_file():
                profile = load_yaml(profile_path)
                print(f"    {pid:16s} {profile.get('name', pid)} ({profile.get('year', '?')})")
            else:
                print(f"    {pid:16s} (missing profile file)")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    showcase = Path(args.showcase).resolve()
    res = validate_demake(showcase, targets_dir=targets_root(args), profile_id=args.profile)
    if args.json:
        print(json.dumps({"ok": res.ok, "errors": res.errors, "warnings": res.warnings, "summary": res.summary}, indent=2))
    else:
        if res.ok:
            s = res.summary
            d = s["dispositions"]
            profiles = s.get("profiles")
            profile_text = f" | profiles: {', '.join(profiles)}" if profiles else ""
            print(
                f"PASS: {s['title']} ({s['source']} -> {s['target']}) | "
                f"{s['feature_count']} features: {d['keep']} keep, {d['compress']} compress, "
                f"{d['substitute']} substitute, {d['drop']} drop | {s['screens']} screens"
                f"{profile_text}"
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
    res = validate_demake(showcase, targets_dir=targets_root(args))
    if not res.ok:
        for err in res.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    md = render_cutsheet(showcase, targets_dir=targets_root(args))
    out_path = Path(args.output).resolve() if args.output else showcase / "CUTSHEET.md"
    out_path.write_text(md, encoding="utf-8")
    print(f"Wrote {out_path}")
    return 0


def _build_artifacts(args: argparse.Namespace) -> int:
    """Compile and verify every selected artifact (no toolchain gate)."""
    showcase = Path(args.showcase).resolve()
    targets = targets_root(args)
    res = validate_demake(showcase, targets_dir=targets, profile_id=args.profile)
    if not res.ok:
        for err in res.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    _, plan, _ = load_showcase_ir(showcase, targets_dir=targets)
    platform_path, base = load_target_platform(plan["target_id"], targets_dir=targets)
    profiles = res.summary.get("profiles") or [None]
    for profile_id in profiles:
        # Each profile gets its own effective platform and output path.
        if profile_id is not None:
            from dmk.rules.profiles import effective_platform
            platform = effective_platform(base, profile_id, platform_path=platform_path)
        else:
            platform = base
        plat_path = targets / plan["target_id"] / "platform.yaml"
        build_script = plat_path.parent / platform["toolchain"]["build_script"]
        try:  # before the build runs anything
            confined(build_script, plat_path.parent)
            if platform["emulator"]["adapter"] == "terminal":
                shared_root(plat_path.parent)  # build.sh imports the shared device
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        platform_artifacts = {
            (a["kind"], a["format"]): a for a in platform["artifacts"]
        }
        env = os.environ.copy()
        if profile_id is not None:
            for key, value in platform.get("build_env", {}).items():
                # Only DMK_* variables may reach the build subprocess: profile
                # content is pack data, not a mechanism to set BASH_ENV/PATH.
                if not key.startswith("DMK_") or key == "DMK_PROFILE":
                    print(f"ERROR: build_env key '{key}' is not allowed (use a DMK_ prefix other than DMK_PROFILE)",
                          file=sys.stderr)
                    return 1
                env[key] = str(value)
            # The selected profile is authoritative; build_env must not forge it.
            env["DMK_PROFILE"] = profile_id

        for i, artifact in enumerate(plan["artifacts"]):
            raw_path = artifact["path"]
            path = raw_path.replace("{profile}", profile_id) if profile_id else raw_path
            plat_artifact = platform_artifacts.get((artifact["kind"], artifact["format"]))
            if plat_artifact is None:
                print(f"ERROR: no platform artifact for {artifact['kind']}/{artifact['format']}", file=sys.stderr)
                return 1
            out_path = (showcase / path).resolve()
            if not out_path.is_relative_to(showcase):
                print(f"ERROR: artifacts[{i}].path escapes the showcase directory", file=sys.stderr)
                return 1
            out_path.parent.mkdir(parents=True, exist_ok=True)
            budget = merged_budget(plat_artifact, artifact, plan)

            cmd = ["bash", str(build_script), str(showcase / "src"), str(out_path)]
            proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
            if proc.stdout:
                print(proc.stdout.rstrip())
            if proc.returncode != 0:
                if proc.stderr:
                    print(proc.stderr.rstrip(), file=sys.stderr)
                return proc.returncode

            verifier = get_verifier(plat_artifact["verifier"])
            result = verifier.verify(out_path, budget, platform)
            if result.errors:
                for err in result.errors:
                    print(f"ARTIFACT CHECK ERROR: {err}", file=sys.stderr)
                return 1
            for warn in result.warnings:
                print(f"WARN: {warn}")
            size = result.facts.get("size_kb")
            size_text = f"{size:.1f} KB" if size is not None else str(out_path.stat().st_size)
            label = f" [{profile_id}]" if profile_id else ""
            print(f"BUILD OK{label}: {out_path} ({size_text}, {result.facts.get('summary', 'verified')})")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    """Check the plan's pinned toolchain before compiling (SPEC-V2 section 6)."""
    targets = targets_root(args)
    showcase = Path(args.showcase).resolve()
    try:
        _, plan, _ = load_showcase_ir(showcase, targets_dir=targets)
        _, platform = load_target_platform(plan["target_id"], targets_dir=targets)
    except (ValueError, FileNotFoundError):
        # Invalid plans are reported by _build_artifacts/validate_demake below.
        return _build_artifacts(args)
    from dmk.doctor import toolchain_status
    toolchain = platform.get("toolchain", {}) or {}
    if not isinstance(toolchain, dict):
        toolchain = {}
    status = toolchain_status(toolchain)
    if status == "mismatch" and not getattr(args, "allow_toolchain_mismatch", False):
        print("ERROR: pinned toolchain version mismatch; pass --allow-toolchain-mismatch to build anyway",
              file=sys.stderr)
        return 1
    if status == "mismatch":
        print("WARNING: building with --allow-toolchain-mismatch (pinned toolchain version mismatch)")
    elif status in {"missing", "unpinned"}:
        print(f"WARNING: pinned toolchain {status}; build.sh will report any install problem")
    return _build_artifacts(args)


def cmd_doctor(args: argparse.Namespace) -> int:
    return doctor(targets_root(args), target=args.target, download=args.download,
                  containers=args.containers, qa=args.qa, as_json=args.json,
                  eprint=lambda text: print(text, file=sys.stderr))


def effective_profile_id(plan: dict[str, Any], platform: dict[str, Any],
                         requested: str | None) -> str | None:
    """Resolve the profile a single-artifact command should use.

    With no ``--profile`` flag, use the plan's selection (its default profile
    when the plan omits the list), matching ``load_showcase_ir`` so that
    check/build/qa agree (review finding, PR #9).
    """
    if not platform.get("profiles"):
        return None
    if requested is not None:
        return requested
    from dmk.rules.profiles import selected_profiles
    chosen = selected_profiles(plan, platform)
    default = platform.get("default_profile")
    return default if default in chosen else chosen[0]


def cmd_qa(args: argparse.Namespace) -> int:
    showcase = Path(args.showcase).resolve()
    targets = targets_root(args)
    res = validate_demake(showcase, targets_dir=targets, profile_id=args.profile)
    if not res.ok:
        for err in res.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    _, plan, _ = load_showcase_ir(showcase, targets_dir=targets)
    platform_path, base = load_target_platform(plan["target_id"], targets_dir=targets)
    profile_id = effective_profile_id(plan, base, getattr(args, "profile", None))
    if profile_id is not None:
        from dmk.rules.profiles import effective_platform
        platform = effective_platform(base, profile_id, platform_path=platform_path)
    else:
        platform = base
    qa_script = plan.get("qa_script_by_profile", {}).get(profile_id, plan["qa_script"]) \
        if profile_id else plan["qa_script"]
    if platform["emulator"]["adapter"] == "terminal":
        return _qa_terminal(targets / plan["target_id"], showcase, {**plan, "qa_script": qa_script},
                            platform, profile_id)
    rom_artifact = first_rom(plan["artifacts"])
    if rom_artifact is None:
        print("ERROR: plan has no ROM artifact the QA adapter can run", file=sys.stderr)
        return 1
    rom_path = showcase / (rom_artifact["path"].replace("{profile}", profile_id)
                           if profile_id else rom_artifact["path"])
    if not rom_path.is_file():
        print(f"ERROR: Built artifact not found at {rom_path}. Run `dmk build` first.", file=sys.stderr)
        return 1

    adapter = platform["emulator"]["adapter"]
    if adapter != "emu_qa":
        print(f"ERROR: Unsupported emulator adapter '{adapter}'", file=sys.stderr)
        return 2

    qa_dir = showcase / "qa"
    report = run_emu_qa(rom_path, qa_script, qa_dir, record_mp4=args.mp4)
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


def _qa_terminal(pack_dir: Path, showcase: Path, plan: dict[str, Any], platform: dict[str, Any],
                 profile: str | None) -> int:
    """QA for line_printer packs: transcripts and timing, no ROM (ROADMAP B5)."""
    try:
        report = run_terminal(pack_dir, showcase, plan, platform, profile=profile)
    except TerminalUnavailable as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    out = showcase / "qa" / "terminal-report.json"
    try:
        confined(out, showcase)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot write the report: {exc}", file=sys.stderr)
        return 1
    print(f"QA {'PASS' if report['ok'] else 'FAIL'}: run={report['run_id']} "
          f"boot_s={report['boot_seconds']} peak_cps={report['peak_cps']} samples={report['samples']}")
    if report["error"]:
        print(f"ERROR: {report['error']}", file=sys.stderr)
    print(f"Report: {out}")
    return 0 if report["ok"] else 1


def cmd_new_target(args: argparse.Namespace) -> int:
    from dmk.scaffold import new_target

    root = Path(args.into).resolve() if args.into else targets_root(args)
    profiles = [p for p in (args.profiles or "").split(",") if p]
    try:
        dest = new_target(args.id, root, paradigm=args.paradigm, artifact=args.artifact,
                          profiles=profiles)
    except FileExistsError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {dest}")
    return 0


def cmd_conformance(args: argparse.Namespace) -> int:
    from dmk.conformance import run_conformance

    pack = targets_root(args) / args.target
    if not (pack / "platform.yaml").is_file():
        print(f"ERROR: target pack not found: {pack}", file=sys.stderr)
        return 1
    try:
        results = run_conformance(pack)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # unreachable QA or transport errors: nothing is recorded
        print(f"ERROR: QA run failed, nothing recorded: {exc}", file=sys.stderr)
        return 2
    ok = True
    for result in results:
        ok = ok and result["ok"]
        probes = " ".join(f"{k}={v}" for k, v in result["probes"].items())
        print(f"{'PASS' if result['ok'] else 'FAIL'}: {result['target']} [{result['profile'] or 'default'}] "
              f"run={result['qa_run_id']} {probes}")
    return 0 if ok else 1


def cmd_migrate(args: argparse.Namespace) -> int:
    from dmk.migrate import upgrade

    path = Path(args.file).resolve()
    if not path.is_file():
        print(f"ERROR: {path} not found", file=sys.stderr)
        return 1
    doc = load_yaml(path)
    try:
        result = upgrade(doc)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    text = yaml.safe_dump(result, sort_keys=False, allow_unicode=True)
    if args.write:
        path.write_text(text, encoding="utf-8")
        print(f"Wrote {path} (schema 2.0)")
    else:
        print(text, end="")
    return 0


def cmd_web(args: argparse.Namespace) -> int:
    out_dir = Path(args.output).resolve()
    try:
        collected: list[str] = []
        manifest = build_web_showcase(
            out_dir, showcases_dir=Path(args.showcases_dir).resolve() if getattr(args, "showcases_dir", None) else None,
            targets_dir=targets_root(args), warnings=collected,
        )
    except (ValueError, yaml.YAMLError, json.JSONDecodeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    for warning in dict.fromkeys(collected):
        print(f"WARNING: {warning}", file=sys.stderr)
    names = ", ".join(s["title"] for s in manifest["showcases"])
    print(f"WEB OK: {out_dir} ({len(manifest['showcases'])} showcases: {names})")
    return 0


def cmd_wiki(args: argparse.Namespace) -> int:
    explicit = bool(args.output)
    out_dir = Path(args.output or "site").resolve()
    targets = targets_root(args)
    showcases = (Path(args.showcases_dir).resolve()
                 if getattr(args, "showcases_dir", None) else validator_module.REPO_ROOT / "showcases")
    try:
        if not args.check:
            result = build_wiki(out_dir, targets_dir=targets, showcases_dir=showcases)
            for warning in dict.fromkeys(result["warnings"]):
                print(f"WARNING: {warning}", file=sys.stderr)
            print(f"WIKI OK: {out_dir / 'wiki'} ({len(result['pages'])} pages)")
            return 0
        if explicit:
            errors = check_wiki(out_dir, targets_dir=targets, showcases_dir=showcases)
        else:
            import tempfile
            with tempfile.TemporaryDirectory() as tmp:
                site_dir = Path(tmp) / "site"
                build_web_showcase(site_dir, showcases_dir=showcases, targets_dir=targets)
                errors = check_wiki(site_dir, targets_dir=targets, showcases_dir=showcases)
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        if errors:
            return 1
        print("WIKI CHECK OK")
        return 0
    except (ValueError, yaml.YAMLError, json.JSONDecodeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def cmd_art(args: argparse.Namespace) -> int:
    from dmk.art import (PackBudgets, load_scene, pack_render,
                         render_contact_sheet, render_scene)

    out_dir = Path(args.out)
    try:
        targets = targets_root(args)
        platform_path, base = load_target_platform(args.target, targets_dir=targets)
        if base.get("profiles"):
            if args.profile is None:
                default = base.get("default_profile")
                if not default or default not in base["profiles"]:
                    raise ValueError(
                        f"target {args.target!r} has profiles but no valid "
                        "default_profile; pass --profile")
                profile_id = default
            else:
                if args.profile not in base["profiles"]:
                    raise ValueError(
                        f"unknown profile {args.profile!r} for target {args.target!r}")
                profile_id = args.profile
            from dmk.rules.profiles import effective_platform
            platform = effective_platform(base, profile_id,
                                          platform_path=platform_path)
        else:
            if args.profile is not None:
                raise ValueError(
                    f"target {args.target!r} has no profiles; --profile is invalid")
            profile_id = None
            platform = base

        grid, render_cfg = load_scene(args.scene)
        buffers = render_scene(grid, config=render_cfg)
        budgets = PackBudgets(max_tiles=args.max_tiles,
                              max_subpalettes=args.max_subpalettes,
                              max_bytes=args.max_bytes,
                              max_colors=args.max_colors)
        packed = pack_render(buffers, platform, fmt=args.format,
                             tile_size=args.tile_size, budgets=budgets,
                             symbol_prefix=args.prefix,
                             allow_oversize=args.allow_oversize)

        out_dir.mkdir(parents=True, exist_ok=True)
        written: list[str] = ["art_report.json"]
        (out_dir / "art_assets.h").write_text(packed.c_header, encoding="utf-8")
        written.append("art_assets.h")
        if packed.palette_bytes:
            (out_dir / "palette.pal").write_bytes(packed.palette_bytes)
            written.append("palette.pal")
        if packed.format in ("gb-2bpp", "gbc-2bpp", "snes-4bpp"):
            (out_dir / "tiles.chr").write_bytes(packed.chr_bytes)
            (out_dir / "tilemap.bin").write_bytes(packed.tilemap_bytes)
            written += ["tiles.chr", "tilemap.bin"]
        elif packed.format == "bitmap":
            (out_dir / "frame.bin").write_bytes(packed.chr_bytes)
            written.append("frame.bin")
        else:
            (out_dir / "screen.txt").write_text(packed.text_grid or "",
                                                encoding=packed.encoding or "utf-8")
            (out_dir / "screen.bin").write_bytes(packed.chr_bytes)
            written += ["screen.txt", "screen.bin"]
        if args.preview:
            render_contact_sheet(buffers, packed, out_dir / "preview.png",
                                 scale=args.scale)
            written.append("preview.png")
        report = {"ok": True, "error": None, **packed.report,
                  "preview_png": "preview.png" if args.preview else None,
                  "files": sorted(written)}
        (out_dir / "art_report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8")
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"art: {packed.target_id} ({packed.format}) -> {out_dir} "
                  f"({packed.unique_tiles} tiles, {len(packed.used_colors)} colors)")
        return 0
    # Scene files are trusted author-supplied Python; any failure inside one
    # (including NameError/RuntimeError/TypeError) must still honour the
    # --json error contract and write art_report.json.  Catch every Exception
    # so KeyboardInterrupt/SystemExit (BaseException) remain intentional.
    except Exception as exc:
        out_dir.mkdir(parents=True, exist_ok=True)
        failure = {"ok": False, "error": str(exc), "target_id": args.target,
                   "profile": args.profile}
        (out_dir / "art_report.json").write_text(
            json.dumps(failure, indent=2), encoding="utf-8")
        if args.json:
            print(json.dumps(failure, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1


MESH_ARTIFACTS = ("model.glb", "preview.png", "tiles.chr", "tilemap.bin",
                  "palette.pal", "art_assets.h", "spritesheet.png", "mesh_report.json")

def _mesh_destination(fd: int) -> int:
    """Refuse to overwrite anything but an owned, bounded failure report."""
    import stat
    from dmk.mesh import io, presets
    with os.scandir(fd) as entries:
        prior = sorted(e.name for e in entries if e.name in MESH_ARTIFACTS)
    if not prior:
        return 0o600
    if prior == ["mesh_report.json"]:
        try:
            with open(prior[0], "rb", opener=lambda p, _: io._walk(Path(p), fd)) as src:
                info = os.fstat(src.fileno())
                if stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid():
                    data = src.read(presets.MAX_JSON + 1)
                    saved = json.loads(data) if len(data) <= presets.MAX_JSON else None
                    if isinstance(saved, dict) and saved.get("ok") is False:
                        return info.st_mode & 0o600
        except (OSError, ValueError, RecursionError):
            pass
    raise ValueError(f"output directory already contains mesh artifacts: {prior}")


def _write_mesh_files(fd: int, files: dict[str, bytes]) -> None:
    from contextlib import suppress
    report_mode = _mesh_destination(fd)
    published: dict[str, os.stat_result] = {}
    try:
        for name, data in files.items():
            tmp = ".mesh-" + os.urandom(16).hex()
            staged = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
            try:
                with os.fdopen(staged, "wb") as dest:
                    dest.write(data)
                    os.fchmod(staged, report_mode if name == "mesh_report.json" else 0o600)
                    published[name] = os.fstat(staged)
                os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
            except BaseException:
                with suppress(FileNotFoundError):
                    os.unlink(tmp, dir_fd=fd)
                raise
    except BaseException:
        for name, saved in published.items():
            with suppress(OSError):
                current = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if current.st_uid == os.geteuid() and os.path.samestat(saved, current):
                    os.unlink(name, dir_fd=fd)
        raise


def cmd_mesh(args: argparse.Namespace) -> int:
    from dmk.mesh import MeshBakeOptions, bake_mesh, check_mesh, io, load_mesh, render_mesh_contact_sheet
    checking, fd = args.mesh_command == "check", None
    limits = dict(preset=args.preset, max_tris=args.max_tris,
                  max_colors=args.max_colors, max_tex_bytes=args.max_tex_bytes)
    try:
        if checking:
            model = load_mesh(args.model) if str(args.model).startswith("builtin:") else Path(args.model)
            report = check_mesh(model, **limits)
        else:
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            fd = io._walk(out.resolve())
            options = MeshBakeOptions(**limits, tex_size=args.tex_size, dither=args.dither,
                                      vertex_snap_bits=args.vertex_snap_bits, use_blender=args.blender,
                                      blender_bin=args.blender_bin, symbol_prefix=args.prefix,
                                      targets_dir=Path(args.targets_dir) if args.targets_dir else None)
            result = bake_mesh(load_mesh(args.input), options)
            files = {"model.glb": result.glb_bytes}
            if args.preview:
                with tempfile.TemporaryDirectory() as staging:
                    preview = Path(staging) / "preview.png"
                    render_mesh_contact_sheet(result, preview, args.panel_size)
                    files[preview.name] = preview.read_bytes()
            packed = result.dkc_packed
            if packed is not None:
                files.update({"tiles.chr": packed.chr_bytes, "tilemap.bin": packed.tilemap_bytes,
                              "palette.pal": packed.palette_bytes, "art_assets.h": packed.c_header.encode(),
                              "spritesheet.png": result.dkc_sheet_png or b""})
            report = {**result.report, "preview_png": "preview.png" if args.preview else None,
                      "files": sorted([*files, "mesh_report.json"])}
            files["mesh_report.json"] = json.dumps(report, indent=2).encode()
            _write_mesh_files(fd, files)
    except Exception as exc:
        payload = {"ok": False, "error": str(exc), "preset": args.preset}
        if not checking and fd is None:
            payload["report_write_error"] = str(exc)
        if fd is not None:
            try:
                _write_mesh_files(fd, {"mesh_report.json": json.dumps(payload, indent=2).encode()})
            except (OSError, ValueError) as error:
                payload["report_write_error"] = str(error)
        print(json.dumps(payload) if args.json else f"ERROR: {exc}", file=sys.stdout if args.json else sys.stderr)
        return 1
    finally:
        if fd is not None:
            os.close(fd)
    if args.json:
        print(json.dumps(report))
    elif checking:
        print(f"mesh check: {args.preset} {'PASS' if report['ok'] else 'FAIL'} "
              f"({report['tris']} tris, {report['tex_bytes']} B tex)")
        for error in report["errors"]:
            print(f"  ERROR: {error}", file=sys.stderr)
    else:
        print(f"mesh: {args.preset} -> {out} ({report['tris']} tris, "
              f"{report['tex_bytes']} B tex, {report['used_colors']} colors)")
    return 0 if report["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dmk", description="Demake Everything CLI (includes `dmk port inspect` for read-only port inventory)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_targets = sub.add_parser("targets", help="List available retro Target Packs")
    p_targets.add_argument("--all", action="store_true", help="Include unlisted packs, with status")
    p_targets.add_argument("--targets-dir", help="Override the target packs directory")
    p_targets.set_defaults(func=cmd_targets)

    p_check = sub.add_parser("check", help="Validate source-spec, platform rules, and demake-plan")
    p_check.add_argument("showcase", help="Path to showcase directory")
    p_check.add_argument("--json", action="store_true", help="Emit JSON result")
    p_check.add_argument("--profile", help="Check only this profile from the plan")
    p_check.add_argument("--targets-dir", help="Override the target packs directory")
    p_check.set_defaults(func=cmd_check)

    p_cut = sub.add_parser("cutsheet", help="Render CUTSHEET.md from validated demake-plan")
    p_cut.add_argument("showcase", help="Path to showcase directory")
    p_cut.add_argument("-o", "--output", help="Optional output markdown path")
    p_cut.add_argument("--targets-dir", help="Override the target packs directory")
    p_cut.set_defaults(func=cmd_cutsheet)

    p_build = sub.add_parser("build", help="Build retro artifact via Target Pack toolchain")
    p_build.add_argument("showcase", help="Path to showcase directory")
    p_build.add_argument("--profile", help="Build only this profile (must be selected by the plan)")
    p_build.add_argument("--targets-dir", help="Override the target packs directory")
    p_build.add_argument("--allow-toolchain-mismatch", action="store_true",
                         help="Build even when the pinned toolchain version differs")
    p_build.set_defaults(func=cmd_build)

    p_qa = sub.add_parser("qa", help="Run headless emulator QA and capture contact sheet")
    p_qa.add_argument("showcase", help="Path to showcase directory")
    p_qa.add_argument("--mp4", action="store_true", help="Also record MP4 video")
    p_qa.add_argument("--profile", help="Use this profile's QA script and artifact")
    p_qa.add_argument("--targets-dir", help="Override the target packs directory")
    p_qa.set_defaults(func=cmd_qa)

    p_art = sub.add_parser(
        "art",
        help="Compile 3D geometry scene into target hardware tiles and contact sheet")
    p_art.add_argument("scene", help="builtin:<name> or a Python file with build_scene()")
    p_art.add_argument("--target", required=True, help="Target pack id")
    p_art.add_argument("--profile", help="Display profile id")
    p_art.add_argument("--targets-dir", help="Override the target packs directory")
    p_art.add_argument("--format", help="Override the hardware pack format")
    p_art.add_argument("--tile-size", type=int, choices=(8, 16), default=8)
    p_art.add_argument("-o", "--out", required=True, help="Output directory")
    p_art.add_argument("--prefix", default="ART", help="C symbol prefix")
    p_art.add_argument("--scale", type=int, default=2, help="Contact sheet upscale")
    p_art.add_argument("--max-tiles", type=int)
    p_art.add_argument("--max-subpalettes", type=int)
    p_art.add_argument("--max-bytes", type=int)
    p_art.add_argument("--max-colors", type=int)
    p_art.add_argument("--allow-oversize", action="store_true")
    p_art.add_argument("--preview", action="store_true", help="Write preview.png")
    p_art.add_argument("--json", action="store_true", help="Emit JSON report")
    p_art.set_defaults(func=cmd_art)

    p_mesh = sub.add_parser("mesh", help="Bake and validate retro PS1/N64/DKC low-poly 3D assets")
    mesh_sub = p_mesh.add_subparsers(dest="mesh_command", required=True)
    p_bake = mesh_sub.add_parser("bake", help="Bake a mesh into budget-checked retro assets")
    p_mcheck = mesh_sub.add_parser("check", help="Validate a mesh against retro budgets")
    for cmd, source in ((p_bake, "input"), (p_mcheck, "model")):
        cmd.add_argument(source, help="builtin:<name>, OBJ or GLB path")
        cmd.add_argument("--preset", choices=("ps1", "n64", "dkc"), required=True)
        cmd.add_argument("--max-tex-bytes", "--tmem-limit", type=int)
        cmd.add_argument("--json", action="store_true")
        cmd.set_defaults(func=cmd_mesh)
    p_mcheck.add_argument("--max-tris", type=int)
    p_mcheck.add_argument("--max-colors", type=int)
    p_bake.add_argument("-o", "--out", required=True, help="Output directory")
    p_bake.add_argument("--tris", "--max-tris", dest="max_tris", type=int)
    p_bake.add_argument("--colors", "--max-colors", dest="max_colors", type=int)
    p_bake.add_argument("--dither", choices=("bayer4x4", "none"), default="bayer4x4")
    p_bake.add_argument("--panel-size", type=int, default=160)
    p_bake.add_argument("--prefix", default="MESH")
    p_bake.add_argument("--blender-bin")
    p_bake.add_argument("--targets-dir")
    p_bake.add_argument("--tex-size", type=int)
    p_bake.add_argument("--vertex-snap-bits", type=int)
    p_bake.add_argument("--blender", action="store_true")
    p_bake.add_argument("--preview", action="store_true")

    p_new = sub.add_parser("new-target", help="Write a new target pack from the template")
    p_new.add_argument("id", help="Target id (lowercase letters, digits, hyphens)")
    p_new.add_argument("--paradigm", default="tilemap", help="ui_paradigm (default: tilemap)")
    p_new.add_argument("--artifact", default=None,
                       help="KIND:FORMAT (default: per-paradigm, transcript for line_printer)")
    p_new.add_argument("--profiles", help="Comma-separated display profile ids")
    p_new.add_argument("--into", help="Write into this directory instead of targets/")
    p_new.add_argument("--targets-dir", help="Override the target packs directory")
    p_new.set_defaults(func=cmd_new_target)

    p_conf = sub.add_parser("conformance", help="Build and QA a pack's skeleton; record the result")
    p_conf.add_argument("target", help="Target pack id")
    p_conf.add_argument("--targets-dir", help="Override the target packs directory")
    p_conf.set_defaults(func=cmd_conformance)

    p_doc = sub.add_parser("doctor", help="Check pinned toolchains per target pack")
    p_doc.add_argument("--target", help="Only check this target pack id")
    p_doc.add_argument("--download", action="store_true",
                       help="Also fetch release archives into the user cache and verify SHA-256")
    p_doc.add_argument("--containers", action="store_true",
                       help="Also check locally cached container images (never pulls)")
    p_doc.add_argument("--qa", action="store_true", help="Probe EMU_QA_URL reachability")
    p_doc.add_argument("--json", action="store_true", help="Emit a JSON report")
    p_doc.add_argument("--targets-dir", help="Override the target packs directory")
    p_doc.set_defaults(func=cmd_doctor)

    p_migrate = sub.add_parser("migrate", help="Upgrade a schema 1.0 IR file to 2.0")
    p_migrate.add_argument("file", help="Path to a schema 1.0 YAML file")
    p_migrate.add_argument("--write", action="store_true", help="Write the upgraded file in place")
    p_migrate.set_defaults(func=cmd_migrate)

    p_web = sub.add_parser("web", help="Build playable static Game Boy web showcase bundle")
    p_web.add_argument("-o", "--output", default="site", help="Output directory (default: site)")
    p_web.add_argument("--targets-dir", help="Override the target packs directory")
    p_web.add_argument("--showcases-dir", help="Override the showcases directory")
    p_web.set_defaults(func=cmd_web)

    p_wiki = sub.add_parser("wiki", help="Build or strictly check the generated platform wiki")
    p_wiki.add_argument("-o", "--output", help="Site directory (default: site)")
    p_wiki.add_argument("--check", action="store_true", help="Strictly check a complete site")
    p_wiki.add_argument("--targets-dir", help="Override the target packs directory")
    p_wiki.add_argument("--showcases-dir", help="Override the showcases directory")
    p_wiki.set_defaults(func=cmd_wiki, output_explicit=False)

    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "port":
        from dmk.port.cli import main as port_main
        return port_main(argv[1:])
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
