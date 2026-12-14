"""Conformance status and the listing rule (SPEC-V2 section 5)."""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any, Callable

from dmk.adapters.emu_qa import run_emu_qa
from dmk.rules.conformance import STEP_PROBES
from dmk.validator import load_yaml, validate_demake

PASSING = {"pass", "weak", "n/a"}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pack_profiles(platform: dict[str, Any]) -> list[str | None]:
    """Profiles whose result the pack needs; ``None`` stands for a pack without profiles."""
    return list(platform.get("profiles", [])) or [None]


def artifact_path(pack_dir: Path, plan: dict[str, Any], profile: str | None) -> Path:
    raw = plan["artifacts"][0]["path"]
    return pack_dir / "conformance" / (raw.replace("{profile}", profile) if profile else raw)


def result_path(pack_dir: Path, profile: str | None) -> Path:
    return pack_dir / "conformance" / "results" / f"{profile or 'default'}.json"


def pack_status(pack_dir: Path) -> tuple[bool, str]:
    """Apply the listing rule to one pack: (listed, reason)."""
    platform = load_yaml(pack_dir / "platform.yaml")
    plan_path = pack_dir / "conformance" / "demake-plan.yaml"
    if not plan_path.is_file():
        return False, "no conformance/demake-plan.yaml"
    plan = load_yaml(plan_path)
    for profile in pack_profiles(platform):
        name = profile or "default"
        res_path = result_path(pack_dir, profile)
        if not res_path.is_file():
            return False, f"no result for {name} (run dmk conformance {platform['id']})"
        result = json.loads(res_path.read_text(encoding="utf-8"))
        failed = sorted(p for p, v in result.get("probes", {}).items() if v not in PASSING)
        if not result.get("ok") or failed:
            return False, f"{name}: failed probes {', '.join(failed) or '(ok is false)'}"
        artifact = artifact_path(pack_dir, plan, profile)
        if not artifact.is_file():
            return False, f"{name}: committed artifact {artifact.name} is missing"
        if result.get("artifact_sha256") != sha256_file(artifact):
            return False, f"{name}: artifact_sha256 does not match {artifact.name} (stale result)"
    return True, "conformant"


def label_steps(script: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """QA steps ready to send: probe-tagged assertions get a ``probe:<name>:<addr>`` label.

    The ``probe`` key is removed (the server never sees it); the input is not mutated.
    """
    out: list[dict[str, Any]] = []
    for step in script:
        step = dict(step)
        probe = step.pop("probe", None)
        if probe and "assert_ram" in step:
            spec = dict(step["assert_ram"])
            spec["label"] = f"probe:{probe}:{spec['addr']}"
            step["assert_ram"] = spec
        out.append(step)
    return out


def evaluate_probes(plan: dict[str, Any], report: dict[str, Any]) -> dict[str, str]:
    """Map an emu-qa report to a verdict per runtime probe (``pass``, ``weak``, ``fail``, ``n/a``)."""
    script = plan.get("qa_script", [])
    not_applicable = plan.get("not_applicable", {})
    assertions = report.get("assertions", [])
    frames = {f.get("label"): f for f in report.get("frames", [])}
    resets = report.get("resets", [])
    verdicts: dict[str, str] = {}
    for probe in STEP_PROBES:
        if probe in not_applicable:
            verdicts[probe] = "n/a"
            continue
        steps = [s for s in script if s.get("probe") == probe]
        expected = sum(1 for s in steps if "assert_ram" in s)
        got = [a for a in assertions if str(a.get("label", "")).startswith(f"probe:{probe}:")]
        ok = len(got) >= expected and all(a.get("passed") for a in got)
        captures = [s["capture"] for s in steps if "capture" in s]
        if probe == "draws":
            ok = ok and bool(captures) and all(
                captures_ok(frames, label) for label in captures)
        if not steps or (not expected and not captures):
            ok = False
        if probe == "save":
            # The readback must follow a real reset that kept SRAM (emu-qa resets[] evidence).
            ok = (ok and bool(resets)
                  and all(r.get("frame_counter_reset") and r.get("sram_preserved") for r in resets)
                  and bool(got) and all(a.get("segment", 0) >= 1 for a in got))
        if not ok:
            verdicts[probe] = "fail"
        else:
            # Until B7 (assert_audio) a sound-register write is the best evidence: weak.
            verdicts[probe] = "weak" if probe == "sound" else "pass"
    return verdicts


def captures_ok(frames: dict[str, Any], label: str) -> bool:
    frame = frames.get(label)
    return bool(frame) and float(frame.get("non_blank_ratio", 0)) > 0


def default_build(conformance_dir: Path, targets_dir: Path, profile: str | None) -> int:
    """Build the skeleton the way `dmk build` does."""
    from dmk.cli import cmd_build

    return cmd_build(argparse.Namespace(showcase=str(conformance_dir), profile=profile,
                                        targets_dir=str(targets_dir)))


def run_conformance(pack_dir: Path, qa: Callable[..., dict[str, Any]] | None = None,
                    build: Callable[..., int] | None = None) -> list[dict[str, Any]]:
    """Build and QA the pack's skeleton once per profile and write results/<profile>.json.

    A build failure or failing probe is recorded as a failing result (or none, when
    nothing was built). An unreachable QA server raises and records nothing: a result
    is evidence of a real run (SPEC-V2 section 5).
    """
    qa = qa or run_emu_qa
    build = build or default_build
    platform = load_yaml(pack_dir / "platform.yaml")
    conformance = pack_dir / "conformance"
    check = validate_demake(conformance, targets_dir=pack_dir.parent)
    if not check.ok:
        raise ValueError("conformance plan invalid: " + "; ".join(check.errors))
    plan = load_yaml(conformance / "demake-plan.yaml")
    results: list[dict[str, Any]] = []
    for profile in pack_profiles(platform):
        result: dict[str, Any] = {
            "schema_version": "2.0", "target": platform["id"], "profile": profile, "ok": False,
            "artifact_sha256": None, "qa_run_id": None, "adapter": platform["emulator"]["adapter"],
            "probes": {"builds": "fail"},
        }
        results.append(result)
        if build(conformance, pack_dir.parent, profile) != 0:
            continue
        artifact = artifact_path(pack_dir, plan, profile)
        result["probes"] = {"builds": "pass"}
        script = plan.get("qa_script_by_profile", {}).get(profile, plan["qa_script"]) if profile else plan["qa_script"]
        with tempfile.TemporaryDirectory() as tmp:
            rep = qa(artifact, label_steps(script), Path(tmp))
        result["probes"].update(evaluate_probes({**plan, "qa_script": script}, rep))
        result["artifact_sha256"] = sha256_file(artifact)
        result["qa_run_id"] = rep.get("run_id")
        result["ok"] = all(v in PASSING for v in result["probes"].values())
        out = result_path(pack_dir, profile)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return results
