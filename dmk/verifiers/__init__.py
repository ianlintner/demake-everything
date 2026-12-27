"""Artifact verifiers, selected by platform artifacts[].verifier (SPEC-V2 section 3)."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Mapping, Protocol

from dmk.rules.timing import effective_cps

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
class VerifyResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)


class Verifier(Protocol):
    id: ClassVar[str]
    kinds: ClassVar[frozenset[str]]
    measures: ClassVar[frozenset[str]]

    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult: ...


REGISTRY: dict[str, Verifier] = {}


def register(verifier: type[Verifier]) -> type[Verifier]:
    REGISTRY[verifier.id] = verifier()
    return verifier


def get_verifier(verifier_id: str) -> Verifier:
    try:
        return REGISTRY[verifier_id]
    except KeyError:
        raise ValueError(f"Unknown verifier '{verifier_id}'") from None


def _size_error(path: Path, data: bytes, budget: Mapping[str, Any]) -> str | None:
    max_kb = budget.get("max_kb")
    if max_kb is None or len(data) / 1024.0 <= max_kb:
        return None
    return f"size {len(data) / 1024.0:.1f} KB exceeds budget max_kb ({max_kb} KB)"


@register
class GbDmgVerifier:
    id = "gb_dmg"
    kinds = frozenset({"rom"})
    measures = frozenset({"max_kb"})

    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult:
        errors: list[str] = []
        if not path.is_file():
            return VerifyResult(errors=[f"ROM not found: {path}"])
        data = path.read_bytes()
        if len(data) < 32768:
            errors.append(f"ROM too small ({len(data)} bytes); minimum Game Boy cartridge is 32768 bytes")
            return VerifyResult(errors=errors)
        errors.extend(e for e in [_size_error(path, data, budget)] if e)
        if data[0x0104:0x0134] != GB_NINTENDO_LOGO:
            errors.append("Invalid Game Boy cartridge logo at 0x0104..0x0133")
        x = 0
        for b in data[0x0134:0x014D]:
            x = (x - b - 1) & 0xFF
        if x != data[0x014D]:
            errors.append(f"Header checksum mismatch: computed 0x{x:02X}, header has 0x{data[0x014D]:02X}")
        stored_global = struct.unpack(">H", data[0x014E:0x0150])[0]
        calc_global = (sum(data) - data[0x014E] - data[0x014F]) & 0xFFFF
        if stored_global != calc_global:
            errors.append(
                f"Global checksum mismatch: computed 0x{calc_global:04X}, header has 0x{stored_global:04X}"
            )
        return VerifyResult(
            errors=errors,
            facts={
                "size_kb": len(data) / 1024.0,
                "summary": "DMG header & checksums verified",
            },
        )


@register
class GbCgbVerifier(GbDmgVerifier):
    """Everything gb_dmg checks, plus the CGB flag at 0x0143 (Color-only 0xC0 or Color-compatible 0x80)."""

    id = "gb_cgb"

    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult:
        res = super().verify(path, budget, platform)
        if res.errors and not path.is_file():
            return res
        data = path.read_bytes()
        if len(data) < 32768:
            return res
        flag = data[0x0143]
        if flag not in (0x80, 0xC0):
            res.errors.append(f"CGB flag at 0x0143 is 0x{flag:02X}; Game Boy Color ROMs need 0x80 or 0xC0")
        res.facts["summary"] = "CGB header, flag & checksums verified"
        return res


@register
class SnesLoromVerifier:
    id = "snes_lorom"
    kinds = frozenset({"rom"})
    measures = frozenset({"max_kb"})

    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult:
        errors: list[str] = []
        if not path.is_file():
            return VerifyResult(errors=[f"ROM not found: {path}"])
        data = path.read_bytes()
        if len(data) < 0x8000 or len(data) % 0x8000:
            errors.append(f"ROM size {len(data)} bytes is not a whole number of 32 KB LoROM banks")
            return VerifyResult(errors=errors)
        errors.extend(e for e in [_size_error(path, data, budget)] if e)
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
        return VerifyResult(
            errors=errors,
            facts={
                "size_kb": len(data) / 1024.0,
                "summary": "LoROM header & checksum verified",
            },
        )


@register
class NesInesVerifier:
    """iNES 1.0 / NES 2.0 header: magic, at least one PRG-ROM bank, and a file length the header accounts for."""

    id = "nes_ines"
    kinds = frozenset({"rom"})
    measures = frozenset({"max_kb"})

    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult:
        if not path.is_file():
            return VerifyResult(errors=[f"ROM not found: {path}"])
        data = path.read_bytes()
        if len(data) < 16:
            return VerifyResult(errors=[f"ROM too small ({len(data)} bytes); an iNES header is 16 bytes"])
        if data[:4] != b"NES\x1a":
            return VerifyResult(errors=["Missing iNES magic b'NES\\x1a' at offset 0"])
        errors = [e for e in [_size_error(path, data, budget)] if e]
        nes2 = (data[7] & 0x0C) == 0x08
        prg_banks, chr_banks = data[4], data[5]
        if nes2:
            prg_msb, chr_msb = data[9] & 0x0F, data[9] >> 4
            if prg_msb == 0x0F or chr_msb == 0x0F:
                errors.append("NES 2.0 exponent-multiplier ROM sizes are not supported")
                return VerifyResult(errors=errors)
            prg_banks |= prg_msb << 8
            chr_banks |= chr_msb << 8
        if prg_banks < 1:
            errors.append("Header declares 0 PRG-ROM banks (16 KB each); a program needs at least 1")
        expected = 16 + (512 if data[6] & 0x04 else 0) + prg_banks * 16384 + chr_banks * 8192
        if len(data) != expected:
            errors.append(f"size {len(data)} bytes does not match the header: expected {expected} "
                          f"(16 header + trainer + {prg_banks} PRG x 16 KB + {chr_banks} CHR x 8 KB)")
        return VerifyResult(
            errors=errors,
            facts={
                "size_kb": len(data) / 1024.0,
                "prg_banks": prg_banks,
                "chr_banks": chr_banks,
                "mapper": (data[6] >> 4) | (data[7] & 0xF0),
                "summary": f"{'NES 2.0' if nes2 else 'iNES 1.0'} header & length verified",
            },
        )


@register
class SizeOnlyVerifier:
    id = "size_only"
    kinds = frozenset({"rom", "disk_image", "executable", "tape_image", "source_deck", "paper_tape", "transcript"})
    measures = frozenset({"max_kb"})

    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult:
        if not path.is_file():
            return VerifyResult(errors=[f"Artifact not found: {path}"])
        data = path.read_bytes()
        errors = [e for e in [_size_error(path, data, budget)] if e]
        return VerifyResult(errors=errors, facts={"size_kb": len(data) / 1024.0, "summary": "size checked"})


def _charset_characters(charset: str) -> set[str] | None:
    """Characters a declared charset can represent; None means charset is undecodable."""
    ascii_set = {chr(c) for c in range(32, 127)} | {"\r", "\n", "\t"}
    if charset == "ascii":
        return ascii_set
    if charset == "ascii-upper":
        # SPEC-V2 section 2: ASCII codes 32 to 95 inclusive, plus CR and LF.
        # This includes / @ _ ~, which the period keyboard can type.
        return {chr(c) for c in range(32, 96)} | {"\r", "\n"}
    if charset == "cp437":
        # Every byte of CP437 is printable, including its extended Latin block.
        return {bytes([b]).decode("cp437") for b in range(32, 256)} | {"\r", "\n", "\t"}
    # Other 8-bit home-computer charsets share printable ASCII at minimum.
    # Reject anything outside that rather than skipping the check entirely.
    if charset in {"petscii", "atascii", "zx81", "teletext"}:
        return ascii_set
    return None


@register
class TranscriptTextVerifier:
    id = "transcript_text"
    kinds = frozenset({"transcript"})
    measures = frozenset({"max_lines", "max_columns", "max_seconds", "charset"})

    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult:
        if not path.is_file():
            return VerifyResult(errors=[f"Transcript not found: {path}"])
        # Bytes, not universal newlines: a CR is an overstrike pass on the same paper row, and every
        # CR and LF costs printing time.
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            return VerifyResult(errors=[f"Transcript is not UTF-8 text: {path.name}"])
        errors: list[str] = []
        lines = text.split("\n")
        if lines[-1] == "":
            lines.pop()
        passes = [p for line in lines for p in line.split("\r")]
        facts: dict[str, Any] = {"lines": len(lines)}
        max_lines = budget.get("max_lines")
        if max_lines is not None and len(lines) > max_lines:
            errors.append(f"max_lines: {len(lines)} lines exceeds budget {max_lines}")
        max_columns = budget.get("max_columns")
        if max_columns is not None:
            longest = max((len(line) for line in passes), default=0)
            facts["max_columns"] = longest
            if longest > max_columns:
                errors.append(f"max_columns: line of {longest} columns exceeds budget {max_columns}")
        charset = budget.get("charset")
        if charset is not None:
            display_charset = platform.get("display", {}).get("charset")
            if display_charset and display_charset != charset:
                errors.append(
                    f"charset: budget '{charset}' does not match display charset '{display_charset}'"
                )
            allowed = _charset_characters(charset)
            if allowed is not None:
                bad = sorted({c for c in text if c not in allowed})
                if bad:
                    errors.append(f"charset: characters {bad!r} are not in {charset}")
        cps, cps_errors = effective_cps(platform.get("timing", {}))
        errors.extend(f"timing.{e}" if e.startswith("timing.") else e for e in cps_errors)
        max_seconds = budget.get("max_seconds")
        max_session = budget.get("max_session_seconds")
        if (max_seconds is not None or max_session is not None) and cps is not None:
            seconds = len(text) / cps
            facts["printing_seconds"] = seconds
            if max_seconds is not None and seconds > max_seconds:
                errors.append(
                    f"max_seconds: {len(text)} characters at {cps:g} char/s takes {seconds:.1f}s "
                    f"(budget {max_seconds}s)"
                )
            if max_session is not None and seconds > max_session:
                errors.append(
                    f"max_session_seconds: {len(text)} characters at {cps:g} char/s takes "
                    f"{seconds:.1f}s (budget {max_session}s)"
                )
        facts["summary"] = "transcript text checked"
        return VerifyResult(errors=errors, facts=facts)


@register
class PaperTapeBytesVerifier:
    id = "paper_tape_bytes"
    kinds = frozenset({"paper_tape"})
    measures = frozenset({"max_bytes"})

    def verify(self, path: Path, budget: Mapping[str, Any], platform: Mapping[str, Any]) -> VerifyResult:
        if not path.is_file():
            return VerifyResult(errors=[f"Paper tape not found: {path}"])
        size = path.stat().st_size
        errors: list[str] = []
        max_bytes = budget.get("max_bytes")
        if max_bytes is not None and size > max_bytes:
            errors.append(f"max_bytes: {size} bytes exceeds budget {max_bytes}")
        return VerifyResult(errors=errors, facts={"size_bytes": size, "summary": "paper tape size checked"})
