"""Conformance status and the listing rule (SPEC-V2 section 5)."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from dmk.adapters.emu_qa import run_emu_qa
from dmk.adapters.terminal import bound_files, run_terminal
from dmk.paths import confined
from dmk.rules.conformance import PROBES, STEP_PROBES, _na_condition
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


SHA_RE = re.compile(r"^[0-9a-f]{64}$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
PLACEHOLDER_RUN_IDS = {"to-fill", "todo", "tbd", "none", "null", "fake", "placeholder"}
STATUSES = {"pass", "weak", "fail", "n/a"}


def _result_problem(result: Any, platform: dict[str, Any], plan: dict[str, Any],
                    profile: str | None, artifact: Path) -> str | None:
    """Why a result file cannot back a listing, or None when it can."""
    if not isinstance(result, dict):
        return "malformed result (not a JSON object)"
    if result.get("schema_version") != "2.0":
        return f"schema_version must be '2.0', got {result.get('schema_version')!r}"
    if result.get("target") != platform["id"]:
        return f"target {result.get('target')!r} does not match pack '{platform['id']}'"
    if result.get("profile") != profile:
        return f"profile {result.get('profile')!r} does not match expected {profile!r}"
    if result.get("ok") is not True:
        return "ok is not true"
    run_id = result.get("qa_run_id")
    if (not isinstance(run_id, str) or not RUN_ID_RE.match(run_id)
            or run_id.lower() in PLACEHOLDER_RUN_IDS):
        return f"qa_run_id {run_id!r} is not a real QA run id"
    sha = result.get("artifact_sha256")
    if not isinstance(sha, str) or not SHA_RE.match(sha):
        return "artifact_sha256 is not a sha256 hex digest"
    probes = result.get("probes")
    if not isinstance(probes, dict):
        return "probes is missing or not an object"
    declared_na = plan.get("not_applicable", {})
    declared_na = declared_na if isinstance(declared_na, dict) else {}
    for probe in PROBES:
        status = probes.get(probe)
        if status is None:
            return f"probe {probe} has no status"
        if status not in STATUSES:
            return f"probe {probe} has unknown status {status!r}"
        if status == "n/a" and (probe == "builds" or probe not in declared_na
                                or not _na_condition(probe, platform)[0]):
            return f"probe {probe} is n/a but the pack may not claim that"
        if probe in declared_na and status != "n/a":
            return f"probe {probe} is declared not applicable but the result says {status}"
        if status == "weak" and probe != "sound":
            return f"probe {probe} cannot be weak"
        if status not in PASSING:
            return f"failed probes {probe}"
    extra = sorted(set(probes) - set(PROBES))
    if extra:
        return f"unknown probes {', '.join(map(str, extra))}"
    if sha != sha256_file(artifact):
        return f"artifact_sha256 does not match {artifact.name} (stale result)"
    return None


def pack_status(pack_dir: Path) -> tuple[bool, str]:
    """Apply the listing rule to one pack: (listed, reason). Fails closed on any bad input."""
    try:
        return _pack_status(pack_dir)
    except Exception as exc:  # malformed YAML/JSON, bad shapes: never list on an error
        return False, f"unreadable conformance data: {type(exc).__name__}: {exc}"


def _pack_status(pack_dir: Path) -> tuple[bool, str]:
    # Every path is confined before it is read or hashed.
    platform = load_yaml(confined(pack_dir / "platform.yaml", pack_dir))
    # SPEC-V2 section 6: from ticket 4 the listing rule also requires a real
    # toolchain pin. Doctor checks the installed toolchain; this static check
    # only verifies the declared pin, so CI can apply it without a toolchain.
    from dmk.doctor import pin_complete
    if not pin_complete(platform.get("toolchain", {}) or {}):
        return False, "toolchain is not pinned (version, source.url and source.sha256 required)"
    plan_path = pack_dir / "conformance" / "demake-plan.yaml"
    confined(plan_path, pack_dir)
    if not plan_path.is_file():
        return False, "no conformance/demake-plan.yaml"
    try:
        plan = load_yaml(plan_path)
        if not isinstance(plan, dict):
            raise ValueError("not a mapping")
        artifact_path(pack_dir, plan, None)
    except Exception as exc:
        return False, f"malformed plan demake-plan.yaml: {exc}"
    for profile in pack_profiles(platform):
        name = profile or "default"
        res_path = result_path(pack_dir, profile)
        confined(res_path, pack_dir)
        if not res_path.is_file():
            return False, f"no result for {name} (run dmk conformance {platform['id']})"
        try:
            result = json.loads(res_path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            return False, f"{name}: malformed result JSON: {exc}"
        artifact = artifact_path(pack_dir, plan, profile)
        confined(artifact, pack_dir / "conformance")
        if not artifact.is_file():
            return False, f"{name}: committed artifact {artifact.name} is missing"
        problem = _result_problem(result, platform, plan, profile, artifact)
        if problem:
            return False, f"{name}: {problem}"
        # A transcript alone does not identify the run: a terminal result binds every file it read.
        adapter = _effective(pack_dir, platform, profile).get("emulator", {}).get("adapter")
        if result.get("adapter") != adapter:
            return False, f"{name}: result is from adapter {result.get('adapter')!r}, not {adapter!r}"
        if adapter == "terminal" and result.get("bindings") != bound_files(pack_dir, plan, profile):
            return False, f"{name}: a file bound by the result changed (stale result)"
    return True, "conformant"


def _effective(pack_dir: Path, platform: dict[str, Any], profile: str | None) -> dict[str, Any]:
    if profile is None:
        return platform
    from dmk.rules.profiles import effective_platform
    confined(pack_dir / "profiles" / f"{profile}.yaml", pack_dir)
    return effective_platform(platform, profile, platform_path=pack_dir / "platform.yaml")


def label_steps(script: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """QA steps ready to send: probe-tagged assertions get a ``probe:<name>:<addr>`` label.

    The ``probe`` key is removed (the server never sees it); the input is not mutated.
    """
    out: list[dict[str, Any]] = []
    for step in script:
        step = dict(step)
        probe = step.pop("probe", None)
        if step.get("reset") is True:
            step["reset"] = "soft"  # the QA server takes a mode; true means a soft reset
        if probe and "assert_ram" in step:
            spec = dict(step["assert_ram"])
            spec["label"] = f"probe:{probe}:{spec['addr']}"
            step["assert_ram"] = spec
            if probe == "save":
                # Ask the server for the value itself, as post-reset readback evidence.
                step["read_ram"] = list(dict.fromkeys([*step.get("read_ram", []), spec["addr"]]))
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
    # A failed assertion the probes cannot claim (untagged) or a report the server
    # marks not ok fails every applicable probe: nothing may pass over a failure.
    run_failed = report.get("ok") is False or any(
        not a.get("passed") and not str(a.get("label", "")).startswith("probe:")
        for a in assertions)
    for probe in STEP_PROBES:
        if probe in not_applicable:
            verdicts[probe] = "n/a"
            continue
        if run_failed:
            verdicts[probe] = "fail"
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
        if probe == "input" and any(a.get("kind") == "rom" for a in plan.get("artifacts", [])):
            # A ROM must show the input changed memory: the value read after the stimulus
            # differs from the value read before it.
            ok = ok and len(got) >= 2 and got[0].get("actual") != got[-1].get("actual")
        if probe == "save":
            # The readback must follow a real reset that kept SRAM (emu-qa resets[] evidence).
            ok = (ok and bool(resets)
                  and all(r.get("frame_counter_reset") and r.get("sram_preserved") for r in resets)
                  and bool(got) and all(a.get("segment", 0) >= 1 for a in got)
                  and all(read_back(report.get("ram_reads", []), a) for a in got))
        if not ok:
            verdicts[probe] = "fail"
        else:
            # Until B7 (assert_audio) a sound-register write is the best evidence: weak.
            verdicts[probe] = "weak" if probe == "sound" else "pass"
    return verdicts


def read_back(ram_reads: list[dict[str, Any]], assertion: dict[str, Any]) -> bool:
    """Whether a post-reset ``ram_reads`` entry carries the value the assertion saw."""
    def num(raw: Any) -> int | None:
        try:
            return int(raw, 0) if isinstance(raw, str) else int(raw)
        except (TypeError, ValueError):
            return None

    want_addr = num(assertion.get("addr")) if "addr" in assertion else None
    for read in ram_reads:
        if read.get("segment", 0) < 1 or read.get("value") != assertion.get("actual"):
            continue
        if want_addr is None or num(read.get("addr")) == want_addr:
            return True
    return False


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
    platform = load_yaml(confined(pack_dir / "platform.yaml", pack_dir))
    conformance = pack_dir / "conformance"
    confined(conformance / "demake-plan.yaml", pack_dir)
    check = validate_demake(conformance, targets_dir=pack_dir.parent,
                            conformance_required=True)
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
        out = result_path(pack_dir, profile)
        confined(out.parent, pack_dir)  # results are never removed or written through a link
        out.unlink(missing_ok=True)  # a stale pass must not outlive a failed rebuild or QA run
        if build(conformance, pack_dir.parent, profile) != 0:
            continue
        artifact = artifact_path(pack_dir, plan, profile)
        result["probes"] = {"builds": "pass"}
        script = plan.get("qa_script_by_profile", {}).get(profile, plan["qa_script"]) if profile else plan["qa_script"]
        effective = _effective(pack_dir, platform, profile)
        result["adapter"] = effective["emulator"]["adapter"]
        if result["adapter"] == "terminal":  # transcript evidence: no ROM labels or RAM evaluation
            rep = run_terminal(pack_dir, conformance, {**plan, "qa_script": script}, effective,
                               profile=profile)
            result["probes"].update(rep["probes"])
            if rep["ok"]:  # a failed run may have no complete set of files to bind
                result["bindings"] = bound_files(pack_dir, plan, profile)
            result["metrics"] = {k: v for k, v in rep.items() if k not in ("ok", "probes", "run_id")}
        else:
            with tempfile.TemporaryDirectory() as tmp:
                rep = qa(artifact, label_steps(script), Path(tmp))
            result["probes"].update(evaluate_probes({**plan, "qa_script": script}, rep))
        result["qa_run_id"] = rep.get("run_id")
        try:
            result["artifact_sha256"] = sha256_file(confined(artifact, conformance))
        except (OSError, ValueError):
            continue  # nothing readable inside the pack: ok stays false
        result["ok"] = (all(v in PASSING for v in result["probes"].values())
                        and (result["adapter"] != "terminal" or rep["ok"]))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return results
