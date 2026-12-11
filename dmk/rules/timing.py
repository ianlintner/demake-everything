"""Timing budget rules (SPEC-V2 section 4)."""
from __future__ import annotations

from typing import Any, Mapping


def effective_cps(timing: Mapping[str, Any], label: str = "timing") -> tuple[float | None, list[str]]:
    """Return characters/second, deriving it from baud when explicit cps is absent."""
    errors: list[str] = []
    cps = timing.get("chars_per_second")
    baud = timing.get("baud")
    bits = timing.get("bits_per_char")
    if baud is not None and bits is not None:
        derived = baud / bits
        if cps is not None and cps > derived:
            errors.append(
                f"{label}.chars_per_second: {cps} exceeds baud / bits_per_char ({derived:g})"
            )
        if cps is None:
            cps = derived
    return cps, errors


def validate_timing(platform: Mapping[str, Any], plan: Mapping[str, Any]) -> list[str]:
    timing = platform.get("timing", {})
    cps, errors = effective_cps(timing)
    if platform.get("display", {}).get("ui_paradigm") == "line_printer" and cps is None:
        errors.append("timing.chars_per_second: line_printer needs chars_per_second or baud and bits_per_char")
    budget = plan.get("timing_budget", {})
    boot = timing.get("boot_seconds")
    max_boot = budget.get("max_boot_seconds")
    if boot is not None and max_boot is not None and max_boot > boot:
        errors.append(f"timing_budget.max_boot_seconds: {max_boot} exceeds platform boot_seconds ({boot})")
    return errors
