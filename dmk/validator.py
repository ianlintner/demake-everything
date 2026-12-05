"""Deterministic schema, capability, and hardware budget validator for Demake Everything."""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS_DIR = REPO_ROOT / "schemas"
TARGETS_DIR = REPO_ROOT / "targets"

# Canonical Nintendo Game Boy cartridge logo bytes at 0x0104..0x0133
GB_NINTENDO_LOGO = bytes([
    0xCE, 0xED, 0x66, 0x66, 0xCC, 0x0D, 0x00, 0x0B,
    0x03, 0x73, 0x00, 0x83, 0x00, 0x0C, 0x00, 0x0D,
    0x00, 0x08, 0x11, 0x1F, 0x88, 0x89, 0x00, 0x0E,
    0xDC, 0xCC, 0x6E, 0xE6, 0xDD, 0xDD, 0xD9, 0x99,
    0xBB, 0xBB, 0x67, 0x63, 0x6E, 0x0E, 0xEC, 0xCC,
    0xDD, 0xDC, 0x99, 0x9F, 0xBB, 0xB9, 0x33, 0x3E,
])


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


def load_schema(name: str) -> dict[str, Any]:
    schema_path = SCHEMAS_DIR / f"{name}.schema.json"
    with schema_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_schema(doc: dict[str, Any], schema_name: str, label: str) -> list[str]:
    schema = load_schema(schema_name)
    validator = jsonschema.Draft202012Validator(schema)
    errors = []
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path)):
        loc = ".".join(str(p) for p in err.absolute_path) or "<root>"
        errors.append(f"[{label}] schema error at {loc}: {err.message}")
    return errors


def load_target_platform(target_id: str, targets_dir: Path | None = None) -> tuple[Path, dict[str, Any]]:
    base = targets_dir or TARGETS_DIR
    platform_path = base / target_id / "platform.yaml"
    if not platform_path.is_file():
        raise FileNotFoundError(f"Target pack not found: {platform_path}")
    return platform_path, load_yaml(platform_path)


def validate_demake(showcase_dir: Path, targets_dir: Path | None = None) -> ValidationResult:
    """Run full deterministic schema + era capability + budget checks on a showcase directory."""
    errors: list[str] = []
    warnings: list[str] = []

    source_path = showcase_dir / "source-spec.yaml"
    plan_path = showcase_dir / "demake-plan.yaml"
    if not source_path.is_file():
        return ValidationResult(ok=False, errors=[f"Missing {source_path}"])
    if not plan_path.is_file():
        return ValidationResult(ok=False, errors=[f"Missing {plan_path}"])

    source = load_yaml(source_path)
    plan = load_yaml(plan_path)

    errors.extend(validate_schema(source, "source-spec", "source-spec.yaml"))
    errors.extend(validate_schema(plan, "demake-plan", "demake-plan.yaml"))

    target_id = plan.get("target_id")
    if not target_id:
        return ValidationResult(ok=False, errors=errors or ["Missing target_id in demake-plan.yaml"])

    try:
        _, platform = load_target_platform(target_id, targets_dir=targets_dir)
    except FileNotFoundError as exc:
        errors.append(str(exc))
        return ValidationResult(ok=False, errors=errors)

    errors.extend(validate_schema(platform, "platform-spec", f"targets/{target_id}/platform.yaml"))
    if errors:
        return ValidationResult(ok=False, errors=errors)

    # Cross-reference IDs
    if plan["source_id"] != source["id"]:
        errors.append(
            f"source_id mismatch: demake-plan has '{plan['source_id']}' != source-spec '{source['id']}'"
        )

    # Hardware ROM ceiling check
    plan_max_kb = plan["artifact"]["max_rom_kb"]
    plat_max_kb = platform["hardware"]["max_rom_kb"]
    if plan_max_kb > plat_max_kb:
        errors.append(
            f"Planned ROM budget ({plan_max_kb} KB) exceeds {platform['name']} limit ({plat_max_kb} KB)"
        )

    # Control button legality check
    valid_buttons = set(platform["input"]["buttons"])
    for ctrl in plan["controls"]:
        btn = ctrl["button"]
        # Allow compound chords like 'UP/DOWN' or 'A+B' if every part is valid
        parts = [p.strip() for p in btn.replace("+", "/").split("/") if p.strip()]
        illegal = [p for p in parts if p not in valid_buttons]
        if illegal:
            errors.append(
                f"Control '{btn}' references button(s) {illegal} not available on {platform['name']} (valid: {sorted(valid_buttons)})"
            )

    # Feature coverage & era capability rules
    features_by_id = {f["id"]: f for f in source["features"]}
    seen_dispositions: set[str] = set()
    counts = {"keep": 0, "compress": 0, "substitute": 0, "drop": 0}
    caps = platform["capabilities"]

    for disp in plan["dispositions"]:
        fid = disp["feature_id"]
        action = disp["action"]
        if fid in seen_dispositions:
            errors.append(f"Duplicate disposition for feature '{fid}'")
            continue
        seen_dispositions.add(fid)
        if fid not in features_by_id:
            errors.append(f"Disposition references unknown feature '{fid}' not in source-spec.yaml")
            continue

        counts[action] += 1
        feat = features_by_id[fid]
        missing_caps = [cap for cap in feat["requires"] if caps.get(cap, "none") == "none"]

        # Core era legality rule: you CANNOT 'keep' a feature whose required capability is 'none' on target
        if action == "keep" and missing_caps:
            errors.append(
                f"Illegal disposition: feature '{fid}' is marked 'keep' but requires {missing_caps}, "
                f"which are unsupported ('none') on {platform['name']}. Use 'substitute' or 'drop'."
            )

        # 'compress' still preserves the mechanism — cannot rely on a totally missing hard capability like network/browser_dom
        hard_missing = [c for c in missing_caps if c in {"network", "browser_dom", "gpu_3d", "multitasking"}]
        if action == "compress" and hard_missing:
            errors.append(
                f"Illegal disposition: feature '{fid}' is marked 'compress' but requires {hard_missing} "
                f"which do not exist on {platform['name']}. Use 'substitute' or 'drop'."
            )

        if action in {"compress", "substitute"} and not disp.get("era_replacement"):
            errors.append(
                f"Feature '{fid}' is marked '{action}' but omits 'era_replacement' explaining the retro equivalent."
            )

        if action == "drop" and feat["priority"] == "core":
            warnings.append(
                f"Core feature '{fid}' is dropped on {platform['name']}; verify the demake still preserves the app's soul."
            )

    missing_features = sorted(set(features_by_id) - seen_dispositions)
    if missing_features:
        errors.append(f"Unaccounted source features missing from demake-plan.yaml: {missing_features}")

    return ValidationResult(
        ok=not errors,
        errors=errors,
        warnings=warnings,
        summary={
            "source": source["name"],
            "target": platform["name"],
            "title": plan["title"],
            "feature_count": len(features_by_id),
            "dispositions": counts,
            "screens": len(plan["screens"]),
        },
    )


def verify_gb_rom(rom_path: Path, max_rom_kb: float) -> list[str]:
    """Verify compiled DMG Game Boy ROM size, Nintendo logo, and header checksum."""
    errors: list[str] = []
    if not rom_path.is_file():
        return [f"ROM not found: {rom_path}"]

    data = rom_path.read_bytes()
    size_kb = len(data) / 1024.0
    if len(data) < 32768:
        errors.append(f"ROM too small ({len(data)} bytes); minimum Game Boy cartridge is 32768 bytes")
        return errors
    if size_kb > max_rom_kb:
        errors.append(f"ROM size {size_kb:.1f} KB exceeds planned max_rom_kb ({max_rom_kb} KB)")

    logo = data[0x0104:0x0134]
    if logo != GB_NINTENDO_LOGO:
        errors.append("Invalid Game Boy cartridge logo at 0x0104..0x0133")

    # Header checksum over 0x0134..0x014C stored at 0x014D
    x = 0
    for b in data[0x0134:0x014D]:
        x = (x - b - 1) & 0xFF
    if x != data[0x014D]:
        errors.append(f"Header checksum mismatch: computed 0x{x:02X}, header has 0x{data[0x014D]:02X}")

    # Global 16-bit checksum at 0x014E..0x014F (sum of all bytes except 0x014E, 0x014F)
    stored_global = struct.unpack(">H", data[0x014E:0x0150])[0]
    calc_global = (sum(data) - data[0x014E] - data[0x014F]) & 0xFFFF
    if stored_global != calc_global:
        errors.append(f"Global checksum mismatch: computed 0x{calc_global:04X}, header has 0x{stored_global:04X}")

    return errors


def verify_snes_rom(rom_path: Path, max_rom_kb: float) -> list[str]:
    """Verify a LoROM SNES cartridge: size, internal header map mode, and checksum/complement."""
    errors: list[str] = []
    if not rom_path.is_file():
        return [f"ROM not found: {rom_path}"]

    data = rom_path.read_bytes()
    size_kb = len(data) / 1024.0
    if len(data) < 0x8000 or len(data) % 0x8000:
        errors.append(f"ROM size {len(data)} bytes is not a whole number of 32 KB LoROM banks")
        return errors
    if size_kb > max_rom_kb:
        errors.append(f"ROM size {size_kb:.1f} KB exceeds planned max_rom_kb ({max_rom_kb} KB)")

    hdr = 0x7FC0
    title = data[hdr:hdr + 21].rstrip(b"\x00 ")
    if not title or not all(0x20 <= b < 0x7F for b in title):
        errors.append("Internal header title at 0x7FC0 is not printable ASCII (LoROM header missing?)")
    map_mode = data[hdr + 0x15]
    if map_mode & 0x0F != 0x00:
        errors.append(f"Map mode 0x{map_mode:02X} is not LoROM")

    complement, checksum = struct.unpack("<HH", data[hdr + 0x1C:hdr + 0x20])
    if (complement ^ checksum) != 0xFFFF:
        errors.append(f"Checksum complement mismatch: 0x{complement:04X} ^ 0x{checksum:04X} != 0xFFFF")
    calc = sum(data) & 0xFFFF
    if calc != checksum:
        errors.append(f"Checksum mismatch: computed 0x{calc:04X}, header has 0x{checksum:04X}")
    return errors
