"""Game Boy Color pack (targets/gbc) and the gb_cgb verifier."""
from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

from dmk.conformance import pack_status
from dmk.validator import load_yaml, validate_schema
from dmk.verifiers import GB_NINTENDO_LOGO, REGISTRY, get_verifier

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "targets" / "gbc"
CONFORMANCE_ROM = PACK / "conformance" / "build" / "conformance.gbc"
DMG_SHOWCASE_ROM = ROOT / "showcases" / "blockcraft-gb" / "build" / "blockcraft-89.gb"


def make_rom(cgb_flag: int, size: int = 32768) -> bytes:
    """A minimal Game Boy ROM with a valid logo and both checksums."""
    data = bytearray(size)
    data[0x0104:0x0134] = GB_NINTENDO_LOGO
    data[0x0143] = cgb_flag
    x = 0
    for b in data[0x0134:0x014D]:
        x = (x - b - 1) & 0xFF
    data[0x014D] = x
    total = (sum(data) - data[0x014E] - data[0x014F]) & 0xFFFF
    data[0x014E:0x0150] = struct.pack(">H", total)
    return bytes(data)


class TestPack(unittest.TestCase):
    def setUp(self) -> None:
        self.platform = load_yaml(PACK / "platform.yaml")

    def test_pack_loads_and_matches_schema(self) -> None:
        self.assertEqual(self.platform["id"], "gbc")
        self.assertEqual(validate_schema(self.platform, "platform-spec", "platform.yaml"), [])
        self.assertEqual(self.platform["display"]["ui_paradigm"], "tilemap")
        self.assertEqual(self.platform["emulator"]["adapter"], "emu_qa")
        self.assertEqual(
            self.platform["artifacts"],
            [{"kind": "rom", "format": "gb-cgb", "ext": ".gbc", "verifier": "gb_cgb", "limits": {"max_kb": 32}}],
        )

    def test_toolchain_pin_equals_gameboy(self) -> None:
        gameboy = load_yaml(ROOT / "targets" / "gameboy" / "platform.yaml")
        self.assertEqual(self.platform["toolchain"], gameboy["toolchain"])

    def test_pack_is_listed_as_conformant(self) -> None:
        listed, reason = pack_status(PACK)
        self.assertTrue(listed, reason)

    def test_build_script_selects_color_only_header(self) -> None:
        self.assertIn("-Wm-yC", (PACK / "build.sh").read_text())


class TestVerifier(unittest.TestCase):
    def verify(self, data: bytes, budget: dict | None = None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.gbc"
            path.write_bytes(data)
            return get_verifier("gb_cgb").verify(path, budget or {"max_kb": 32}, {})

    def test_registered_with_rom_kind_and_max_kb(self) -> None:
        v = REGISTRY["gb_cgb"]
        self.assertEqual(v.kinds, frozenset({"rom"}))
        self.assertEqual(v.measures, frozenset({"max_kb"}))

    def test_accepts_color_only_and_color_compatible(self) -> None:
        for flag in (0x80, 0xC0):
            with self.subTest(flag=hex(flag)):
                self.assertEqual(self.verify(make_rom(flag)).errors, [])

    def test_rejects_other_flag_values(self) -> None:
        for flag in (0x00, 0x7F, 0x81, 0xC1, 0xFF):
            with self.subTest(flag=hex(flag)):
                errors = self.verify(make_rom(flag)).errors
                self.assertTrue(any("0x0143" in e for e in errors), errors)

    def test_still_checks_dmg_header_rules(self) -> None:
        bad_logo = bytearray(make_rom(0xC0))
        bad_logo[0x0110] ^= 0xFF
        self.assertTrue(any("logo" in e for e in self.verify(bytes(bad_logo)).errors))
        bad_sum = bytearray(make_rom(0xC0))
        bad_sum[0x014D] ^= 0xFF
        self.assertTrue(any("Header checksum" in e for e in self.verify(bytes(bad_sum)).errors))
        self.assertTrue(any("exceeds budget" in e for e in self.verify(make_rom(0xC0, 65536)).errors))

    def test_rejects_truncated_and_missing(self) -> None:
        self.assertTrue(self.verify(make_rom(0xC0)[:0x100]).errors)
        self.assertTrue(get_verifier("gb_cgb").verify(Path("/does/not/exist"), {}, {}).errors)

    def test_accepts_real_conformance_rom(self) -> None:
        self.assertTrue(CONFORMANCE_ROM.is_file(), "build the gbc conformance ROM first")
        res = get_verifier("gb_cgb").verify(CONFORMANCE_ROM, {"max_kb": 32}, {})
        self.assertEqual(res.errors, [])
        self.assertIn(CONFORMANCE_ROM.read_bytes()[0x0143], (0x80, 0xC0))

    def test_rejects_dmg_showcase_rom(self) -> None:
        self.assertTrue(DMG_SHOWCASE_ROM.is_file())
        res = get_verifier("gb_cgb").verify(DMG_SHOWCASE_ROM, {"max_kb": 64}, {})
        self.assertTrue(any("0x0143" in e for e in res.errors), res.errors)


if __name__ == "__main__":
    unittest.main()
