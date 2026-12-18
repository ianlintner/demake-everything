"""Artifact kind/budget rules (SPEC-V2 section 3)."""
from __future__ import annotations

from typing import Any, Mapping

from dmk.verifiers import get_verifier

# Which budget keys apply to which artifact kind. A key outside this set is an error.
KIND_KEYS: dict[str, frozenset[str]] = {
    "rom": frozenset({"max_kb"}),
    "disk_image": frozenset({"max_kb", "max_files", "media"}),
    "tape_image": frozenset({"max_kb", "max_load_seconds"}),
    "executable": frozenset({"max_kb", "max_ram_kb"}),
    "source_deck": frozenset({"max_cards", "max_lines", "max_columns"}),
    "paper_tape": frozenset({"max_bytes"}),
    "transcript": frozenset({"max_lines", "max_columns", "max_seconds", "charset"}),
}


def merged_budget(platform_artifact: Mapping[str, Any],
                  plan_artifact: Mapping[str, Any],
                  plan: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The exact budget check and build verify against (SPEC-V2 sections 3, 4).

    ``max_session_seconds`` is a plan-level timing constraint, not an artifact
    measure: only verifiers that can measure printing time consume it at build
    time, and check must not require every verifier to list it (review, PR #9).
    """
    budget = dict(platform_artifact.get("limits", {}))
    budget.update(plan_artifact.get("budget", {}))
    if plan is not None:
        max_session = plan.get("timing_budget", {}).get("max_session_seconds")
        if max_session is not None:
            verifier_id = platform_artifact.get("verifier")
            measures = get_verifier(verifier_id).measures if verifier_id else frozenset()
            if "max_session_seconds" in measures or "max_seconds" in measures:
                budget["max_session_seconds"] = max_session
    return budget


def validate_artifacts(plan_artifacts: list[Mapping[str, Any]],
                       platform_artifacts: list[Mapping[str, Any]],
                       display: Mapping[str, Any],
                       plan: Mapping[str, Any] | None = None) -> list[str]:
    errors: list[str] = []
    available = {(a["kind"], a["format"]): a for a in platform_artifacts}
    for index, artifact in enumerate(plan_artifacts):
        loc = f"artifacts[{index}]"
        key = (artifact.get("kind"), artifact.get("format"))
        plat = available.get(key)
        if plat is None:
            errors.append(f"{loc}: no platform artifact of kind '{key[0]}' and format '{key[1]}'")
            continue
        # Plan timing constraints (max_session_seconds) are verified by the
        # verifier at build time when it can measure them; they are not fields
        # an artifact declares, so check must not demand a `measures` entry.
        check_budget = merged_budget(plat, artifact)
        budget_loc = f"{loc}.budget"
        kind = artifact["kind"]
        for field, value in artifact.get("budget", {}).items():
            if field not in KIND_KEYS.get(kind, frozenset()):
                errors.append(f"{budget_loc}.{field}: does not apply to artifact kind '{kind}'")
            if field.startswith("max_") and field in plat.get("limits", {}) \
                    and value > plat["limits"][field]:
                unit = " KB" if field == "max_kb" else ""
                limit = plat["limits"][field]
                errors.append(
                    f"{budget_loc}.{field}: {value} exceeds platform limit ({limit}{unit})"
                )
        for field, value in check_budget.items():
            if field == "media" and "media" in plat.get("limits", {}) \
                    and value != plat["limits"]["media"]:
                errors.append(f"{budget_loc}.media: '{value}' does not match platform media")
            if field == "charset" and display.get("charset") and value != display["charset"]:
                errors.append(f"{budget_loc}.charset: '{value}' does not match display charset")
        try:
            verifier = get_verifier(plat["verifier"])
        except ValueError as exc:
            errors.append(f"{loc}: {exc}")
            continue
        if kind not in verifier.kinds:
            errors.append(f"{loc}: verifier {verifier.id} does not accept kind '{kind}'")
        for field in check_budget:
            if field.startswith("max_") and field not in verifier.measures:
                errors.append(f"{budget_loc}.{field}: verifier {verifier.id} cannot measure it")
    return errors


def validate_line_printer_artifacts(plan_artifacts: list[Mapping[str, Any]],
                                    platform_artifacts: list[Mapping[str, Any]]) -> list[str]:
    """A line_printer plan must produce a transcript (SPEC-V2 section 2)."""
    if any(a.get("kind") == "transcript" for a in plan_artifacts):
        return []
    available = ", ".join(sorted({str(a.get("kind")) for a in platform_artifacts})) or "none"
    return [f"artifacts: line_printer plans must produce a transcript "
            f"(platform offers: {available})"]


def first_rom(artifacts: list[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The first ROM entry, for the QA path today (SPEC-V2 section 7)."""
    return next((a for a in artifacts if a.get("kind") == "rom"), None)
