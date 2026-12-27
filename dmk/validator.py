"""Deterministic schema, capability, and hardware budget validator for Demake Everything."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from dmk.migrate import upgrade
from dmk.paths import confined, confined_tree
from dmk.rules.artifacts import (first_rom, validate_artifacts,
                                  validate_line_printer_artifacts)
from dmk.rules.conformance import (validate_conformance_plan,
                                    validate_line_printer_script)
from dmk.rules.input import validate_controls
from dmk.rules.profiles import (effective_platform, load_profiles,
                                selected_profiles, validate_build_env)
from dmk.rules.timing import validate_timing
from dmk.verifiers import get_verifier

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS_DIR = REPO_ROOT / "schemas"
V1_SCHEMAS_DIR = SCHEMAS_DIR / "v1"
TARGETS_DIR = REPO_ROOT / "targets"


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping")
    return data


def load_schema(name: str, version: str = "2.0") -> dict[str, Any]:
    directory = V1_SCHEMAS_DIR if version == "1.0" else SCHEMAS_DIR
    with (directory / f"{name}.schema.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_schema(doc: dict[str, Any], schema_name: str, label: str,
                    version: str = "2.0") -> list[str]:
    schema = load_schema(schema_name, version)
    validator = jsonschema.Draft202012Validator(schema)
    errors = []
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path)):
        loc = ".".join(str(p) for p in err.absolute_path) or "<root>"
        errors.append(f"[{label}] schema error at {loc}: {err.message}")
    return errors


def load_document(path: Path, schema_name: str, label: str,
                  warnings: list[str]) -> tuple[dict[str, Any], list[str]]:
    """Read one IR file, validate its declared version, then upgrade and validate as v2."""
    doc = load_yaml(path)
    version = str(doc.get("schema_version", ""))
    if version not in ("1.0", "2.0"):
        return doc, [f"[{label}] schema error at schema_version: unsupported version {version!r}"]
    errors = validate_schema(doc, schema_name, label, version=version)
    if version == "1.0":
        warnings.append(f"schema 1.0 is deprecated; run dmk migrate {path}")
        # Report schema errors against the declared version before migrating:
        # a document missing a required 1.0 field cannot be upgraded, and the
        # raw schema error names the field for the caller.
        if errors:
            return doc, errors
        try:
            doc = upgrade(doc)
        except ValueError as exc:
            return doc, [f"[{label}] migration error: {exc}"]
        errors.extend(validate_schema(doc, schema_name, label))
    return doc, errors


def load_showcase_ir(showcase_dir: Path, targets_dir: Path | None = None,
                     warnings: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Load a showcase's source, upgraded plan and upgraded platform for readers.

    Readers must not index the raw YAML: 1.0 files stay valid (SPEC-V2 section 7).
    """
    diag: list[str] = []
    confined_tree(showcase_dir)
    source, source_errors = load_document(showcase_dir / "source-spec.yaml",
                                          "source-spec", "source-spec.yaml", diag)
    plan, plan_errors = load_document(showcase_dir / "demake-plan.yaml",
                                      "demake-plan", "demake-plan.yaml", diag)
    errors = source_errors + plan_errors
    if errors:
        raise ValueError("; ".join(errors))
    if warnings is not None:
        warnings.extend(diag)
    _, platform = load_target_platform(plan["target_id"], targets_dir=targets_dir, warnings=warnings)
    if platform.get("profiles"):
        chosen = selected_profiles(plan, platform)
        default = platform.get("default_profile")
        profile_id = default if default in chosen else chosen[0]
        platform_path, _ = load_target_platform(plan["target_id"], targets_dir=targets_dir)
        platform = effective_platform(platform, profile_id, platform_path=platform_path)
    return source, plan, platform


def load_target_platform(target_id: str, targets_dir: Path | None = None,
                         warnings: list[str] | None = None) -> tuple[Path, dict[str, Any]]:
    base = targets_dir or TARGETS_DIR
    platform_path = base / target_id / "platform.yaml"
    confined(platform_path.parent, base)
    confined_tree(platform_path.parent)
    if not platform_path.is_file():
        raise FileNotFoundError(f"Target pack not found: {platform_path}")
    platform = load_yaml(platform_path)
    if str(platform.get("schema_version")) == "1.0":
        if warnings is not None:
            warnings.append(f"schema 1.0 is deprecated; run dmk migrate {platform_path}")
        platform = upgrade(platform)
    return platform_path, platform


def _validate_single(source: dict[str, Any], plan: dict[str, Any],
                     platform: dict[str, Any], errors: list[str],
                     warnings: list[str],
                     conformance_required: bool = False) -> dict[str, Any]:
    """Validate one source/plan against one (possibly profile-merged) platform."""
    label = f"targets/{platform['id']}/platform.yaml"
    prefix = f"[{platform['profile']}] " if "profile" in platform else ""
    errors.extend(validate_schema(platform, "platform-spec", label))

    # Cross-reference IDs
    if plan.get("source_id") != source.get("id"):
        errors.append(
            f"source_id mismatch: demake-plan has '{plan.get('source_id')}' != source-spec '{source['id']}'"
        )

    errors.extend(prefix + e for e in validate_artifacts(
        plan.get("artifacts", []), platform.get("artifacts", []), platform.get("display", {}),
        plan=plan,
    ))
    line_printer = platform.get("display", {}).get("ui_paradigm") == "line_printer"
    if line_printer:
        errors.extend(prefix + e for e in validate_line_printer_artifacts(
            plan.get("artifacts", []), platform.get("artifacts", [])))
    errors.extend(prefix + e for e in validate_controls(plan.get("controls", []), platform))
    errors.extend(prefix + e for e in validate_timing(platform, plan))
    script = plan.get("qa_script", [])
    if "profile" in platform:
        script = plan.get("qa_script_by_profile", {}).get(platform["profile"], script)
    if line_printer:
        errors.extend(prefix + e for e in validate_line_printer_script(script, platform))
    is_conformance = (conformance_required
                      or plan.get("source_id") == "conformance-probe"
                      or "not_applicable" in plan)
    if is_conformance or any("probe" in s for s in script):
        errors.extend(prefix + e for e in validate_conformance_plan(
            {**plan, "qa_script": script}, platform, require_all=is_conformance))

    # Feature coverage & era capability rules
    features_by_id = {f["id"]: f for f in source["features"]}
    seen_dispositions: set[str] = set()
    counts = {"keep": 0, "compress": 0, "substitute": 0, "drop": 0}
    caps = platform["capabilities"]

    for disp in plan["dispositions"]:
        fid = disp["feature_id"]
        action = disp["action"]
        if fid in seen_dispositions:
            errors.append(prefix + f"Duplicate disposition for feature '{fid}'")
            continue
        seen_dispositions.add(fid)
        if fid not in features_by_id:
            errors.append(prefix + f"Disposition references unknown feature '{fid}' not in source-spec.yaml")
            continue

        counts[action] += 1
        feat = features_by_id[fid]
        missing_caps = [cap for cap in feat["requires"] if caps.get(cap, "none") == "none"]

        # Core era legality rule: you CANNOT 'keep' a feature whose required capability is 'none'
        if action == "keep" and missing_caps:
            errors.append(
                prefix + f"Illegal disposition: feature '{fid}' is marked 'keep' but requires {missing_caps}, "
                f"which are unsupported ('none') on {platform['name']}. Use 'substitute' or 'drop'."
            )

        hard_missing = [c for c in missing_caps if c in {"network", "browser_dom", "gpu_3d", "multitasking"}]
        if action == "compress" and hard_missing:
            errors.append(
                prefix + f"Illegal disposition: feature '{fid}' is marked 'compress' but requires {hard_missing} "
                f"which do not exist on {platform['name']}. Use 'substitute' or 'drop'."
            )

        if action in {"compress", "substitute"} and not disp.get("era_replacement"):
            errors.append(
                prefix + f"Feature '{fid}' is marked '{action}' but omits 'era_replacement' explaining the retro equivalent."
            )

        if action == "drop" and feat["priority"] == "core":
            warnings.append(
                prefix + f"Core feature '{fid}' is dropped on {platform['name']}; verify the demake still preserves the app's soul."
            )

    missing_features = sorted(set(features_by_id) - seen_dispositions)
    if missing_features:
        errors.append(prefix + f"Unaccounted source features missing from demake-plan.yaml: {missing_features}")

    rom_artifact = first_rom(plan.get("artifacts", []))
    return {
        "source": source["name"],
        "target": platform["name"],
        "title": plan["title"],
        "feature_count": len(features_by_id),
        "dispositions": counts,
        "screens": len(plan["screens"]),
        "artifact": rom_artifact,
    }


def validate_demake(showcase_dir: Path, targets_dir: Path | None = None,
                    profile_id: str | None = None,
                    conformance_required: bool = False) -> ValidationResult:
    """Run deterministic checks on a showcase, once per selected profile.

    ``conformance_required`` is set by `dmk conformance`: its plan is always a
    conformance plan, even without a source_id/not_applicable marker.

    Packs without profiles behave as before; plans with profiles are checked
    against each selected profile's effective platform (SPEC-V2 section 2).
    """
    errors: list[str] = []
    warnings: list[str] = []

    try:
        confined_tree(showcase_dir)
    except ValueError as exc:
        return ValidationResult(ok=False, errors=[str(exc)])

    source_path = showcase_dir / "source-spec.yaml"
    plan_path = showcase_dir / "demake-plan.yaml"
    if not source_path.is_file():
        return ValidationResult(ok=False, errors=[f"Missing {source_path}"])
    if not plan_path.is_file():
        return ValidationResult(ok=False, errors=[f"Missing {plan_path}"])

    source, source_errors = load_document(source_path, "source-spec", "source-spec.yaml", warnings)
    plan, plan_errors = load_document(plan_path, "demake-plan", "demake-plan.yaml", warnings)
    errors.extend(source_errors)
    errors.extend(plan_errors)
    if errors:
        return ValidationResult(ok=False, errors=errors, warnings=warnings)

    target_id = plan.get("target_id")
    if not target_id:
        return ValidationResult(ok=False, errors=errors or ["Missing target_id in demake-plan.yaml"])

    try:
        platform_path, base_platform = load_target_platform(target_id, targets_dir=targets_dir,
                                                            warnings=warnings)
    except (FileNotFoundError, ValueError) as exc:
        errors.append(str(exc))
        return ValidationResult(ok=False, errors=errors, warnings=warnings)

    label = f"targets/{target_id}/platform.yaml"
    if load_yaml(platform_path).get("schema_version") == "1.0":
        errors.extend(validate_schema(
            load_yaml(platform_path), "platform-spec", label, version="1.0"
        ))
    errors.extend(validate_schema(base_platform, "platform-spec", label))
    errors.extend(validate_build_env(base_platform.get("build_env", {}), label))

    profile_ids = list(base_platform.get("profiles", []))
    if profile_ids:
        load_profiles(base_platform, platform_path, errors)
    if errors:
        return ValidationResult(ok=False, errors=errors, warnings=warnings)

    if not profile_ids:
        selected: list[str | None] = [None]
    else:
        try:
            selected = list(selected_profiles(plan, base_platform))
        except ValueError as exc:
            errors.append(f"profiles: {exc}")
            return ValidationResult(ok=False, errors=errors, warnings=warnings)
    # The path requirement applies to the plan, not to a particular check run:
    # `check --profile X` must not bypass it (review finding, PR #9).
    if len(selected_profiles(plan, base_platform) if profile_ids else [None]) > 1:
        for i, artifact in enumerate(plan.get("artifacts", [])):
            if "{profile}" not in artifact.get("path", ""):
                errors.append(
                    f"artifacts[{i}].path: must contain '{{profile}}' when a plan selects multiple profiles"
                )
    for pid in plan.get("qa_script_by_profile", {}):
        if pid not in profile_ids:
            errors.append(f"qa_script_by_profile.{pid}: unknown profile for pack '{target_id}'")
    if errors:
        return ValidationResult(ok=False, errors=errors, warnings=warnings)
    if profile_id is not None:
        if profile_id not in selected:
            errors.append(f"profiles: plan does not select profile '{profile_id}'")
            return ValidationResult(ok=False, errors=errors, warnings=warnings)
        selected = [profile_id]

    summary: dict[str, Any] = {}
    for pid in selected:
        try:
            platform = (effective_platform(base_platform, pid, platform_path=platform_path)
                        if profile_ids else base_platform)
        except (FileNotFoundError, ValueError) as exc:
            errors.append(f"[{pid}] {exc}" if profile_ids else str(exc))
            continue
        if profile_ids and not platform.get("display"):
            errors.append(f"[{pid}] display: every selected profile must supply a complete display")
            continue
        if profile_ids:
            errors.extend(validate_schema(platform, "platform-spec", label))
        current = _validate_single(source, plan, platform, errors, warnings,
                                   conformance_required=conformance_required)
        if profile_ids and not summary:
            summary = current
        elif not profile_ids:
            summary = current

    if profile_ids:
        summary["profiles"] = selected
    return ValidationResult(ok=not errors, errors=errors, warnings=warnings, summary=summary)


# Compatibility wrappers: callers outside the CLI can still verify a ROM by path.
def verify_gb_rom(rom_path: Path, max_rom_kb: float) -> list[str]:
    return get_verifier("gb_dmg").verify(rom_path, {"max_kb": max_rom_kb}, {}).errors


def verify_snes_rom(rom_path: Path, max_rom_kb: float) -> list[str]:
    return get_verifier("snes_lorom").verify(rom_path, {"max_kb": max_rom_kb}, {}).errors