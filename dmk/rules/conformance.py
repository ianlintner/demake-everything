"""Conformance plan rules (SPEC-V2 section 5): the six probes and mechanical N/A."""
from __future__ import annotations

import operator
from typing import Any, Mapping

PROBES = ("builds", "boots", "input", "draws", "sound", "save")
# `builds` is evidenced by `dmk build`, not by a QA step, so plans tag only these.
STEP_PROBES = ("boots", "input", "draws", "sound", "save")
ASSERTION_KEYS = ("assert_ram", "assert_text", "expect", "expect_bell")
# Steps that act on the program as a user would; `wait` and `capture` do not.
STIMULUS_KEYS = ("hold", "press", "type", "key", "keys")
FRAMES_PER_SECOND = 60
DEFAULT_HOLD_FRAMES = 6  # the QA server's default for a hold step
OPS = {"==": operator.eq, "!=": operator.ne, ">=": operator.ge, ">": operator.gt,
       "<=": operator.le, "<": operator.lt}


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


def _is_stimulus(step: Mapping[str, Any]) -> bool:
    return any(key in step for key in STIMULUS_KEYS)


def _step_frames(step: Mapping[str, Any]) -> int:
    frames = step.get("wait", 0) if isinstance(step.get("wait"), int) else 0
    if _is_stimulus(step):
        frames += step["frames"] if isinstance(step.get("frames"), int) else DEFAULT_HOLD_FRAMES
    return frames


def _boot_errors(script: list[Mapping[str, Any]], tagged: dict[str, list[int]],
                 platform: Mapping[str, Any], plan: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    indexes = tagged.get("boots", [])
    evidence = [i for i in indexes if any(k in script[i] for k in ASSERTION_KEYS)]
    if not evidence:
        return errors
    first_assertion = next((i for i, st in enumerate(script)
                            if any(k in st for k in ASSERTION_KEYS)), None)
    boot = evidence[0]
    if first_assertion != boot:
        errors.append("probe 'boots': the boots assertion must be the first assertion in qa_script")
    limits = [v for v in (platform.get("timing", {}).get("boot_seconds"),
                          plan.get("timing_budget", {}).get("max_boot_seconds")) if v is not None]
    if limits:
        seconds = min(limits)
        frames = sum(_step_frames(script[i]) for i in range(boot + 1))
        if frames > seconds * FRAMES_PER_SECOND:
            errors.append(f"probe 'boots': the boots assertion is reached after {frames} frames, "
                          f"beyond boot_seconds {seconds:g} ({int(seconds * FRAMES_PER_SECOND)} frames)")
    return errors


def _input_errors(script: list[Mapping[str, Any]], tagged: dict[str, list[int]],
                  plan: Mapping[str, Any]) -> list[str]:
    evidence = [i for i in tagged.get("input", []) if any(k in script[i] for k in ASSERTION_KEYS)]
    if not evidence:
        return []
    rom = any(a.get("kind") == "rom" for a in plan.get("artifacts", []))
    rams = [i for i in evidence if "assert_ram" in script[i]]
    if not rom or not rams:
        boots = tagged.get("boots", [-1])[0]
        if not any(_is_stimulus(script[i]) for i in range(boots + 1, evidence[-1])):
            return ["probe 'input': no input stimulus (hold, press, type) before the input assertion"]
        return []
    if len(rams) < 2:
        return ["probe 'input': a ROM plan needs an assert_ram before the stimulus and one after it "
                "(tagged probe: input), so the value is shown to change"]
    before, after = rams[0], rams[-1]
    pre, post = script[before]["assert_ram"], script[after]["assert_ram"]
    if not any(_is_stimulus(script[i]) for i in range(before + 1, after)):
        return ["probe 'input': no input stimulus between the before and after assertions"]
    if pre.get("addr") != post.get("addr"):
        return ["probe 'input': the before and after assertions must watch the same address"]
    if pre.get("op") != "==" or post.get("op") not in OPS:
        return ["probe 'input': the before assertion must use op '==' and the after op must be a comparison"]
    if OPS[post["op"]](pre.get("value"), post.get("value")):
        return ["probe 'input': the after assertion also holds for the before value, so no change is shown"]
    return []


TRANSCRIPT_STEP_KEYS = frozenset({"type", "expect", "expect_bell", "within_s", "probe", "reset"})
TRANSCRIPT_PROBES = ("boots", "input", "draws", "sound", "save")


def validate_line_printer_script(script: list[Mapping[str, Any]],
                                  platform: Mapping[str, Any]) -> list[str]:
    """Static transcript-only step and probe-evidence rules (SPEC-V2 section 4)."""
    errors: list[str] = []
    for index, step in enumerate(script):
        # `reset: true` is a transcript step because section 5 needs it for save.
        if set(step) == {"reset"} and step.get("reset") is True:
            continue
        if not (set(step) & {"type", "expect", "expect_bell"}):
            bad_keys = sorted(set(step) - {"probe"})
            first_key = bad_keys[0] if bad_keys else "?"
            errors.append(
                f"qa_script[{index}].{first_key}: line_printer plans use transcript steps only "
                f"(type, expect, expect_bell, within_s, probe, reset: true); "
                f"frame key(s) {', '.join(bad_keys) or 'unknown'} are not allowed here"
            )
            continue
        extra = set(step) - TRANSCRIPT_STEP_KEYS
        if extra:
            named = ", ".join(sorted(extra))
            errors.append(f"qa_script[{index}].{sorted(extra)[0]}: line_printer transcript step "
                          f"may only use type, expect, expect_bell, within_s, probe, reset; "
                          f"frame key(s) {named} are not allowed here")
    tagged: dict[str, list[int]] = {}
    for index, step in enumerate(script):
        tag = step.get("probe")
        if tag in TRANSCRIPT_PROBES:
            tagged.setdefault(tag, []).append(index)
    for index in tagged.get("sound", []):
        if script[index].get("expect_bell") is not True:
            errors.append(f"probe 'sound': a line_printer plan needs expect_bell: true as evidence")
    for index in tagged.get("draws", []):
        if "expect" not in script[index]:
            errors.append(f"probe 'draws': a line_printer plan needs an expect as evidence")
    for index in tagged.get("input", []):
        if "expect" not in script[index]:
            errors.append(f"probe 'input': a line_printer plan needs an expect as evidence")
    boot_limit = platform.get("timing", {}).get("boot_seconds")
    for index in tagged.get("boots", []):
        step = script[index]
        if "expect" not in step or "within_s" not in step:
            errors.append("probe 'boots': a line_printer plan needs an expect with within_s")
        elif boot_limit is not None and step["within_s"] > boot_limit:
            errors.append(f"probe 'boots': within_s {step['within_s']} exceeds "
                          f"boot_seconds {boot_limit}")
    for index in tagged.get("save", []):
        if "expect" not in script[index]:
            continue
        # The evidence is a sequence: type, reset: true, expect (SPEC-V2 section 5).
        typed = [i for i in range(index) if "type" in script[i]]
        resets = [i for i in range(index) if set(script[i]) == {"reset"}
                  and script[i].get("reset") is True]
        if not typed or not resets or max(resets) < max(typed):
            errors.append("probe 'save': a line_printer plan needs a type step, then reset: true, "
                          "then an expect")
        elif index < max(resets):
            errors.append("probe 'save': the expect must come after reset: true")
    return errors


def validate_conformance_plan(plan: Mapping[str, Any], platform: Mapping[str, Any],
                              require_all: bool = True) -> list[str]:
    """Check probe tags and, for conformance plans, coverage of all six probes.

    A ``probe:`` tag is never decorative: in any plan the tagged step must
    carry the evidence section 5 requires for that probe (SPEC-V2 section 5).
    Only conformance plans must cover all six probes.
    """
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
        indexes = tagged.get(probe, [])
        if not require_all and not indexes:
            # Outside a conformance plan an absent probe needs no coverage,
            # but any present tag is still checked below.
            continue
        if probe in not_applicable:
            continue
        if not indexes:
            errors.append(f"probe '{probe}': no step in qa_script is tagged probe: {probe}")
            continue
        if not any(_has_evidence(script[i], probe) for i in indexes):
            errors.append(f"probe '{probe}': no tagged step carries an assertion "
                          f"({', '.join(ASSERTION_KEYS)}{', or a capture' if probe == 'draws' else ''})")
        if probe == "save":
            first = min(indexes)
            resets = [i for i in range(first) if "reset" in script[i]]
            if not resets:
                errors.append("probe 'save': a reset step must come before the step that reads the value back")
            elif any(script[i]["reset"] is not True for i in resets):
                errors.append("probe 'save': a reset step must be exactly 'reset: true'")
            else:
                prior = [i for i in range(resets[-1]) if "wait" not in script[i] or _is_stimulus(script[i])
                         or any(k in script[i] for k in ASSERTION_KEYS + ("capture", "reset"))]
                if not prior or not _is_stimulus(script[prior[-1]]):
                    errors.append("probe 'save': the step before the reset must be the trigger "
                                  "(an input stimulus that makes the program write)")
    errors.extend(_boot_errors(script, tagged, platform, plan))
    errors.extend(_input_errors(script, tagged, plan))
    return errors
