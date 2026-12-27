"""Display profile rules (SPEC-V2 section 2).

A profile lives at ``targets/<pack>/profiles/<id>.yaml`` and narrows or replaces
fields of its pack's base platform.  This module holds the merge/narrowing
rules, plan profile selection and the offline palette frame check (A10 data).
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Any, Mapping

from dmk.paths import confined

# Ordinal capability enums list the weakest value first; all others are nominal.
ORDINAL_CAPABILITIES = frozenset({
    "keyboard_full", "high_res_text", "gpu_3d", "audio_voice", "multitasking",
})

# Metadata is required and never merged. Every other top-level key must appear
# in the merge table below.
METADATA_KEYS = frozenset({"schema_version", "id", "pack", "name", "year"})
MERGE_KEYS = frozenset({
    "capabilities", "emulator", "timing", "build_env", "display", "input",
    "palette", "text_attributes",
})
WHOLE_REPLACE_KEYS = frozenset({"display", "input", "palette", "text_attributes"})


def profiles_dir(platform_path: Path) -> Path:
    return platform_path.parent / "profiles"


def load_profiles(platform: Mapping[str, Any], platform_path: Path,
                  errors: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """Load each profile the pack declares; stray files and missing ids are errors."""
    declared = list(platform.get("profiles", []))
    default = platform.get("default_profile")
    if default is not None and default not in declared:
        if errors is not None:
            errors.append(f"profiles: default_profile '{default}' is not listed in profiles")
    directory = profiles_dir(platform_path)
    found = {p.stem for p in directory.glob("*.yaml")} if directory.is_dir() else set()
    for stray in sorted(found - set(declared)):
        if errors is not None:
            errors.append(f"profiles: stray profile file '{stray}.yaml' is not listed in the pack")
    out: dict[str, dict[str, Any]] = {}
    for pid in declared:
        path = directory / f"{pid}.yaml"
        try:
            confined(path, directory)
        except ValueError as exc:
            if errors is not None:
                errors.append(f"profiles: {exc}")
            continue
        if not path.is_file():
            if errors is not None:
                errors.append(f"profiles: missing profile file '{path.name}'")
            continue
        from dmk.validator import load_yaml, validate_schema
        profile = load_yaml(path)
        if errors is not None:
            errors.extend(validate_schema(profile, "display-profile", f"profiles/{pid}.yaml"))
        if profile.get("pack") != platform.get("id"):
            if errors is not None:
                errors.append(f"profiles[{pid}].pack: '{profile.get('pack')}' does not match pack")
        if profile.get("id") != pid:
            if errors is not None:
                errors.append(f"profiles[{pid}].id: '{profile.get('id')}' does not match file name")
        out[pid] = profile
    return out


def selected_profiles(plan: Mapping[str, Any], platform: Mapping[str, Any]) -> list[str]:
    """Profile ids a plan builds/checks: explicit list, or the pack default."""
    declared = platform.get("profiles", [])
    if not declared:
        return []  # packs without profiles behave exactly as before
    profiles = list(plan.get("profiles", []))
    if not profiles:
        default = platform.get("default_profile")
        if default is None:
            raise ValueError("plan selects no profile and the pack has no default_profile")
        profiles = [default]
    if len(set(profiles)) != len(profiles):
        raise ValueError(f"duplicate profiles in plan: {profiles}")
    declared = platform.get("profiles", [])
    for pid in profiles:
        if pid not in declared:
            raise ValueError(f"unknown profile '{pid}' for pack '{platform.get('id')}'")
    return profiles


def _expand_keys(keys: list[str]) -> set[str]:
    from dmk.rules.input import expanded_keys
    return expanded_keys(keys)


def _narrowing_error(key: str, base: Any, value: Any) -> str | None:
    if key == "capabilities":
        for cap, cap_value in value.items():
            if cap not in base:
                return f"{key}.{cap}: unknown capability"
            allowed = (base[cap], "none") if cap not in ORDINAL_CAPABILITIES else None
            if allowed is None:
                # Ordinal: any value at or before the base value.
                order = CAPABILITY_ORDER.get(cap)
                if order is None or cap_value not in order or base[cap] not in order:
                    return f"{key}.{cap}: unknown value '{cap_value}'"
                if order.index(cap_value) > order.index(base[cap]):
                    return f"{key}.{cap}: '{cap_value}' widens base '{base[cap]}'"
            elif cap_value not in allowed:
                return f"{key}.{cap}: '{cap_value}' widens base '{base[cap]}'"
        return None
    if key == "input":
        base_input = base or {}
        for device in ("buttons", "keyboard", "pointer"):
            if device not in value:
                continue
            if device not in base_input:
                return f"input.{device}: base has no {device} to narrow"
            base_dev, new_dev = base_input[device], value[device]
            if device == "keyboard":
                if set(new_dev) - set(base_dev):
                    return "input.keyboard: profile keys are not a subset of the base"
                if "keys" in new_dev:
                    try:
                        extra = _expand_keys(new_dev["keys"]) - _expand_keys(base_dev.get("keys", []))
                    except ValueError as exc:
                        return f"input.keyboard: {exc}"
                    if extra:
                        return f"input.keyboard.keys: keys {sorted(extra)} are not a subset of the base"
                if "aliases" in new_dev:
                    for alias, physical in new_dev["aliases"].items():
                        if alias in base_dev.get("aliases", {}) and physical != base_dev["aliases"][alias]:
                            return f"input.keyboard.aliases.{alias}: changes the base alias"
            elif device == "pointer":
                if set(new_dev) - set(base_dev):
                    return "input.pointer: profile fields are not a subset of the base"
                if set(new_dev.get("buttons", [])) - set(base_dev.get("buttons", [])):
                    return "input.pointer.buttons: buttons are not a subset of the base"
                if new_dev.get("device", base_dev.get("device")) != base_dev.get("device"):
                    return "input.pointer.device: changes the base pointer device"
            elif device == "buttons":
                if set(new_dev) - set(base_dev):
                    return "input.buttons: buttons are not a subset of the base"
        return None
    return None


# Kept in one place so a new capability is nominal unless explicitly ordinal.
CAPABILITY_ORDER: dict[str, tuple[str, ...]] = {
    "keyboard_full": ("none", "limited", "full"),
    "high_res_text": ("none", "limited", "full"),
    "gpu_3d": ("none", "software", "hardware"),
    "audio_voice": ("none", "pcm", "full"),
    "multitasking": ("none", "cooperative", "preemptive"),
}


def validate_build_env(build_env: Mapping[str, Any], label: str) -> list[str]:
    """build_env may not forge the selected profile (review finding, PR #9)."""
    errors = []
    for key in build_env:
        if key == "DMK_PROFILE" or not key.startswith("DMK_"):
            errors.append(
                f"{label}.build_env.{key}: only DMK_* keys are allowed and DMK_PROFILE is reserved"
            )
    return errors


def validate_profile(profile: Mapping[str, Any], platform: Mapping[str, Any],
                     base_caps: Mapping[str, Any]) -> list[str]:
    """Static checks on a profile document, before merging it into the pack."""
    errors: list[str] = []
    errors.extend(validate_build_env(profile.get("build_env", {}),
                                     f"profiles[{profile.get('id', '?')}]"))
    for key in profile:
        if key not in METADATA_KEYS and key not in MERGE_KEYS:
            errors.append(f"profiles[{profile.get('id', '?')}].{key}: not allowed in a profile")
    if profile.get("pack") != platform.get("id"):
        errors.append(f"profiles[{profile.get('id', '?')}].pack: must equal the pack id")
    for cap, value in profile.get("capabilities", {}).items():
        if cap not in base_caps:
            errors.append(f"capabilities.{cap}: unknown capability")
            continue
        err = _narrowing_error("capabilities", {cap: base_caps[cap]}, {cap: value})
        if err:
            errors.append(err)
    if "input" in profile:
        err = _narrowing_error("input", platform.get("input", {}), profile["input"])
        if err:
            errors.append(err)
    return errors


def effective_platform(platform: Mapping[str, Any], profile_id: str,
                       platform_path: Path | None = None,
                       profiles: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Return the pack with one profile merged in: field merge or whole replace."""
    from copy import deepcopy

    if profiles is None:
        directory = (platform_path or Path(".")).parent / "profiles"
        profile_path = directory / f"{profile_id}.yaml"
        confined(profile_path, directory)
        if not profile_path.is_file():
            raise FileNotFoundError(f"Profile '{profile_id}' not found at {profile_path}")
        from dmk.validator import load_yaml
        profile = load_yaml(profile_path)
    else:
        if profile_id not in profiles:
            raise ValueError(f"unknown profile '{profile_id}'")
        profile = profiles[profile_id]

    if profile.get("schema_version") != "2.0":
        raise ValueError(f"profiles[{profile_id}].schema_version: expected '2.0'")
    if profile.get("id") != profile_id:
        raise ValueError(f"profiles[{profile_id}].id: must equal '{profile_id}'")
    if profile.get("pack") != platform.get("id"):
        raise ValueError(f"profiles[{profile_id}].pack: must equal '{platform.get('id')}'")
    for field in ("name", "year"):
        if field not in profile:
            raise ValueError(f"profiles[{profile_id}].{field}: required metadata is missing")

    errors = validate_profile(profile, platform, platform.get("capabilities", {}))
    if errors:
        raise ValueError("; ".join(errors))

    merged: dict[str, Any] = deepcopy(dict(platform))
    for key, value in profile.items():
        if key in METADATA_KEYS:
            continue
        if key in WHOLE_REPLACE_KEYS:
            merged[key] = deepcopy(value)
        elif key in ("emulator", "timing", "build_env"):
            merged.setdefault(key, {}).update(deepcopy(value))
        elif key == "capabilities":
            caps = dict(merged.get("capabilities", {}))
            caps.update(deepcopy(value))
            merged["capabilities"] = caps
    merged["profile"] = profile_id
    return merged


# --- Offline palette frame check (SPEC-V2 section 2, A10 data) -------------


def _rgb(value: str) -> tuple[int, int, int]:
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


def _png_pixels(path: Path) -> tuple[list[tuple[int, int, int]], int, int]:
    """Decode a small non-interlaced 8-bit truecolour/grayscale PNG using only stdlib."""
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path}: not a PNG")
    pos, idat, width, height, depth, colour, interlace = 8, b"", 0, 0, 0, 0, 0
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if tag == b"IHDR":
            if length != 13 or len(body) != 13:
                raise ValueError(f"{path}: malformed IHDR chunk")
            width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
    if depth != 8 or interlace or colour not in (0, 2, 6):
        raise ValueError(f"{path}: unsupported PNG (depth {depth}, colour {colour}, interlace {interlace})")
    channels = {0: 1, 2: 3, 6: 4}[colour]
    stride = width * channels
    # Captured frames are small; bound decompression so a hostile PNG cannot
    # exhaust memory before the row checks below (review finding, PR #9).
    if width == 0 or height == 0 or stride > 4096 or height > 4096:
        raise ValueError(f"{path}: frame too large ({width}x{height})")
    expected = height * (stride + 1)
    # Captured frames are tiny; bound decompression with a decompressor so a
    # highly compressed hostile PNG cannot exhaust memory.
    decomp = zlib.decompressobj()
    raw = decomp.decompress(idat, expected + 1)
    if len(raw) > expected:
        raise ValueError(f"{path}: PNG image data exceeds declared dimensions")
    if not decomp.eof:
        raise ValueError(f"{path}: truncated or missing zlib stream in PNG image data")
    pixels: list[tuple[int, int, int]] = []
    prev = bytearray(stride)
    offset = 0
    for _ in range(height):
        if offset + stride + 1 > len(raw):
            raise ValueError(f"{path}: truncated PNG image data")
        filter_type = raw[offset]
        line = bytearray(raw[offset + 1:offset + 1 + stride])
        offset += stride + 1
        for i in range(stride):
            a = line[i - channels] if i >= channels else 0
            b = prev[i]
            c = prev[i - channels] if i >= channels else 0
            if filter_type == 1:
                line[i] = (line[i] + a) & 0xFF
            elif filter_type == 2:
                line[i] = (line[i] + b) & 0xFF
            elif filter_type == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xFF
            elif filter_type == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line[i] = (line[i] + pred) & 0xFF
            elif filter_type != 0:
                raise ValueError(f"{path}: unknown PNG filter {filter_type}")
        for x in range(width):
            px = line[x * channels:(x + 1) * channels]
            pixels.append((px[0], px[0], px[0]) if colour == 0 else (px[0], px[1], px[2]))
        prev = line
    return pixels, width, height


def _resolve_palette(profile: Any) -> dict[str, Any]:
    palette = profile.get("palette", profile) if isinstance(profile, Mapping) else {}
    if "generate" in palette:
        levels = palette["generate"]["levels"]
        palette = {
            **palette,
            "colors": [f"#{r}{g}{b}" for r in levels for g in levels for b in levels],
        }
    return palette


def frame_colours_legal(png_path: Path | str, profile: Any) -> tuple[bool, list[str]]:
    """Check a captured frame against a profile's palette data.

    Returns ``(ok, reasons)``. Only the standard library is used: A10 wiring
    into QA is separate work (SPEC-V2 section 9, item 2).
    """
    palette = _resolve_palette(profile)
    colors = [_rgb(c) for c in palette.get("colors", [])]
    if not colors:
        return False, ["palette: no colors to check against"]
    tolerance = int(palette.get("tolerance", 0))
    pixels, width, height = _png_pixels(Path(png_path))
    area = palette.get("active_area")
    if area:
        x0, y0, w, h = (int(area[k]) for k in ("x", "y", "w", "h"))
        selected = []
        for y in range(y0, min(y0 + h, height)):
            selected.extend(pixels[y * width + x0:y * width + min(x0 + w, width)])
        pixels = selected

    def distance(px: tuple[int, int, int]) -> tuple[int, tuple[int, int, int]]:
        best = min(colors, key=lambda c: max(abs(a - b) for a, b in zip(px, c)))
        return max(abs(a - b) for a, b in zip(px, best)), best

    reasons: list[str] = []
    mapped: set[tuple[int, int, int]] = set()
    for px in pixels:
        dist, best = distance(px)
        if dist > tolerance:
            reasons.append(
                f"colour {px} is further than tolerance {tolerance} from palette entries"
            )
            break
        mapped.add(best)
    max_on_screen = int(palette.get("max_on_screen", len(colors)))
    if len(mapped) > max_on_screen:
        reasons.append(
            f"max_on_screen: {len(mapped)} distinct colours exceed limit {max_on_screen}"
        )
    sets = palette.get("sets")
    if sets and mapped:
        free = int(palette.get("free", 0))
        set_colours = [{_rgb(c) for c in s["colors"]} for s in sets]
        # On-screen colours must fit ONE set, plus at most `free` from colors.
        best = min((len(mapped - sc) for sc in set_colours), default=len(mapped))
        if best > free:
            reasons.append(
                f"sets: on-screen colours fit no single set with at most {free} free colour(s)"
            )
    # De-duplicate while keeping the first reason of each kind.
    seen: set[str] = set()
    unique = []
    for reason in reasons:
        kind = reason.split(":", 1)[0]
        if kind not in seen:
            seen.add(kind)
            unique.append(reason)
    return not unique, unique
