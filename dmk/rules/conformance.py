"""Conformance plan rules (SPEC-V2 section 5): the six probes and mechanical N/A."""
from __future__ import annotations

from typing import Any, Mapping

PROBES = ("builds", "boots", "input", "draws", "sound", "save")
# `builds` is evidenced by `dmk build`, not by a QA step, so plans tag only these.
STEP_PROBES = ("boots", "input", "draws", "sound", "save")
ASSERTION_KEYS = ("assert_ram", "assert_text", "expect")


def _na_condition(probe: str, platform: Mapping[str, Any]) -> tuple[bool, str]:
    """Whether N/A is allowed for ``probe`` and the rule text a reason must quote."""
    hardware = platform.get("hardware", {})
    if probe == "sound":
        allowed = hardware.get("audio_channels", 0) == 0 and not hardware.get("bell", False)
        return allowed, "audio_channels: 0"
    if probe == "save":
        allowed = platform.get("capabilities", {}).get("filesystem", "none") == "none"
        return allowed, "filesystem: none"
    return False, ""


def _has_evidence(step: Mapping[str, Any], probe: str) -> bool:
    if any(key in step for key in ASSERTION_KEYS):
        return True
    return probe == "draws" and "capture" in step


def validate_conformance_plan(plan: Mapping[str, Any], platform: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    script = list(plan.get("qa_script", []))
    not_applicable = dict(plan.get("not_applicable", {}))

    for probe, reason in not_applicable.items():
        allowed, rule = _na_condition(probe, platform)
        if not allowed:
            errors.append(f"not_applicable.{probe}: {probe} cannot be N/A here "
                          f"(allowed only when {rule or 'never'} holds on this pack)"
                          if rule else f"not_applicable.{probe}: {probe} can never be N/A")
        elif rule not in str(reason):
            errors.append(f"not_applicable.{probe}: the reason must quote the rule '{rule}'")

    tagged: dict[str, list[int]] = {}
    for index, step in enumerate(script):
        tag = step.get("probe")
        if tag is None:
            continue
        if tag not in STEP_PROBES:
            errors.append(f"qa_script[{index}].probe: unknown probe '{tag}' (one of: {', '.join(STEP_PROBES)})")
            continue
        tagged.setdefault(tag, []).append(index)

    for probe in STEP_PROBES:
        if probe in not_applicable:
            continue
        indexes = tagged.get(probe, [])
        if not indexes:
            errors.append(f"probe '{probe}': no step in qa_script is tagged probe: {probe}")
            continue
        if not any(_has_evidence(script[i], probe) for i in indexes):
            errors.append(f"probe '{probe}': no tagged step carries an assertion "
                          f"({', '.join(ASSERTION_KEYS)}{', or a capture' if probe == 'draws' else ''})")
        if probe == "save":
            first = min(indexes)
            if not any("reset" in script[i] for i in range(first)):
                errors.append("probe 'save': a reset step must come before the step that reads the value back")
    return errors
