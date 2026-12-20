"""Nintendo Entertainment System pack (targets/nes), the nes_ines verifier and B1 symbol asserts."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from dmk.adapters.emu_qa import load_symbols, resolve_symbols
from dmk.conformance import pack_status
from dmk.validator import load_yaml, validate_schema
from dmk.verifiers import REGISTRY, get_verifier

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "targets" / "nes"
CONFORMANCE_ROM = PACK / "conformance" / "build" / "conformance.nes"
CONFORMANCE_SYM = PACK / "conformance" / "build" / "conformance.sym"
PLAN = PACK / "conformance" / "demake-plan.yaml"
GB_ROM = ROOT / "showcases" / "blockcraft-gb" / "build" / "blockcraft-89.gb"


def make_ines(prg: int = 2, chr_: int = 0, flags6: int = 0, flags7: int = 0,
              size: int | None = None, nes2: bool = False, byte9: int = 0) -> bytes:  # byte9: NES 2.0 size MSBs
    """A minimal iNES image whose length matches its header unless ``size`` overrides it."""
    header = bytearray(16)
    header[0:4] = b"NES\x1a"
    header[4] = prg & 0xFF
    header[5] = chr_ & 0xFF
    header[6] = flags6
    header[7] = flags7 | (0x08 if nes2 else 0)
    header[8] = 0
    header[9] = byte9
    trainer = 512 if flags6 & 0x04 else 0
    total = 16 + trainer + prg * 16384 + chr_ * 8192
    data = bytes(header) + bytes(total - 16)
    return data if size is None else data[:size] + bytes(max(size - len(data), 0))


class TestPack(unittest.TestCase):
    def setUp(self) -> None:
        self.platform = load_yaml(PACK / "platform.yaml")

    def test_pack_loads_and_matches_schema(self) -> None:
        self.assertEqual(self.platform["id"], "nes")
        self.assertEqual(validate_schema(self.platform, "platform-spec", "platform.yaml"), [])
        self.assertEqual(self.platform["display"]["ui_paradigm"], "tilemap")
        self.assertEqual(self.platform["emulator"]["adapter"], "emu_qa")
        self.assertEqual(
            self.platform["artifacts"],
            [{"kind": "rom", "format": "nes-ines", "ext": ".nes", "verifier": "nes_ines",
              "limits": {"max_kb": 64}}],
        )

    def test_display_and_input_figures(self) -> None:
        display = self.platform["display"]
        self.assertEqual((display["width"], display["height"]), (256, 240))
        self.assertEqual((display["tile_cols"], display["tile_rows"]), (32, 30))
        self.assertEqual(display["max_colors"], 25)
        self.assertEqual(self.platform["timing"]["frame_rate_hz"], 60.10)
        self.assertEqual(len(self.platform["input"]["buttons"]), 8)
        self.assertEqual(self.platform["hardware"]["audio_channels"], 5)

    def test_toolchain_pin_equals_gameboy(self) -> None:
        gameboy = load_yaml(ROOT / "targets" / "gameboy" / "platform.yaml")
        self.assertEqual(self.platform["toolchain"], gameboy["toolchain"])
        self.assertNotIn("container", self.platform["toolchain"])

    def test_pack_is_listed_as_conformant(self) -> None:
        listed, reason = pack_status(PACK)
        self.assertTrue(listed, reason)

    def test_dmk_targets_lists_all_packs(self) -> None:
        proc = subprocess.run([sys.executable, "-m", "dmk", "targets"], cwd=ROOT,
                              capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for pid in ("gameboy", "gbc", "nes", "snes"):
            self.assertIn(pid, proc.stdout)

    def test_build_script_targets_the_nes_port(self) -> None:
        text = (PACK / "build.sh").read_text()
        self.assertIn("-mmos6502:nes", text)
        self.assertIn("lcc.flags", text)
        self.assertIn("-Wm-yS", text)

    def test_sources_cite_nesdev_and_the_feasibility_gate(self) -> None:
        text = (PACK / "SOURCES.md").read_text()
        self.assertIn("nesdev.org", text)
        for primitive in ("scroll", "sprite", "HUD", "APU"):
            self.assertIn(primitive, text)

    def test_save_is_declared_not_applicable_with_the_rule_quoted(self) -> None:
        plan = load_yaml(PLAN)
        self.assertEqual(self.platform["capabilities"]["filesystem"], "none")
        self.assertIn("filesystem: none", plan["not_applicable"]["save"])
        self.assertEqual(plan["source_id"], "conformance-probe")


class TestVerifier(unittest.TestCase):
    def verify(self, data: bytes, budget: dict | None = None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.nes"
            path.write_bytes(data)
            return get_verifier("nes_ines").verify(path, budget or {"max_kb": 64}, {})

    def test_registered_with_rom_kind_and_max_kb(self) -> None:
        v = REGISTRY["nes_ines"]
        self.assertEqual(v.kinds, frozenset({"rom"}))
        self.assertEqual(v.measures, frozenset({"max_kb"}))

    def test_accepts_ines_1_variants(self) -> None:
        for kwargs in ({"prg": 2}, {"prg": 1, "chr_": 1}, {"prg": 2, "flags6": 0x04},
                       {"prg": 2, "flags6": 0x02}):
            with self.subTest(**kwargs):
                self.assertEqual(self.verify(make_ines(**kwargs)).errors, [])

    def test_accepts_nes2(self) -> None:
        self.assertEqual(self.verify(make_ines(prg=2, nes2=True)).errors, [])
        self.assertEqual(self.verify(make_ines(prg=1, chr_=1, nes2=True)).errors, [])

    def test_accepts_real_conformance_rom(self) -> None:
        self.assertTrue(CONFORMANCE_ROM.is_file(), "build the nes conformance ROM first")
        res = get_verifier("nes_ines").verify(CONFORMANCE_ROM, {"max_kb": 64}, {})
        self.assertEqual(res.errors, [])

    def test_rejects_missing_file(self) -> None:
        self.assertTrue(get_verifier("nes_ines").verify(Path("/does/not/exist"), {}, {}).errors)

    def test_rejects_truncated(self) -> None:
        good = make_ines(prg=2)
        self.assertTrue(self.verify(good[:8]).errors)
        self.assertTrue(self.verify(b"").errors)
        self.assertTrue(any("size" in e for e in self.verify(good[:-1]).errors))

    def test_rejects_wrong_magic(self) -> None:
        bad = bytearray(make_ines(prg=2))
        bad[3] = 0x00
        self.assertTrue(any("magic" in e for e in self.verify(bytes(bad)).errors))
        if GB_ROM.is_file():
            self.assertTrue(any("magic" in e for e in self.verify(GB_ROM.read_bytes()).errors))

    def test_rejects_zero_prg_banks(self) -> None:
        errors = self.verify(make_ines(prg=0, chr_=1)).errors
        self.assertTrue(any("PRG" in e for e in errors), errors)

    def test_rejects_size_mismatch(self) -> None:
        self.assertTrue(any("size" in e for e in self.verify(make_ines(prg=2, size=16 + 16384)).errors))
        self.assertTrue(any("size" in e for e in self.verify(make_ines(prg=1, size=16 + 16384 * 2)).errors))
        # a trainer flag adds 512 bytes the file does not carry
        self.assertTrue(self.verify(make_ines(prg=1, flags6=0x04, size=16 + 16384)).errors)

    def test_rejects_over_budget(self) -> None:
        errors = self.verify(make_ines(prg=2), {"max_kb": 32}).errors
        self.assertTrue(any("exceeds budget" in e for e in errors), errors)
        self.assertEqual(self.verify(make_ines(prg=2), {"max_kb": 64}).errors, [])


class TestSymbolAsserts(unittest.TestCase):
    """B1: QA plans address RAM by symbol name; the committed .sym resolves them."""

    def test_sym_file_is_committed_and_map_noi_are_not(self) -> None:
        self.assertTrue(CONFORMANCE_SYM.is_file())
        names = {p.name for p in (PACK / "conformance" / "build").iterdir()}
        self.assertEqual(names, {"conformance.nes", "conformance.sym"})

    def test_load_symbols_reads_the_named_variables(self) -> None:
        symbols = load_symbols(CONFORMANCE_SYM)
        for name in ("_booted", "_presses", "_sound_writes"):
            self.assertIn(name, symbols)
            self.assertLess(symbols[name] & 0xFFFF, 0x0800, f"{name} must live in the 2 KB internal RAM")

    def test_resolve_symbols_bare_and_offset(self) -> None:
        symbols = load_symbols(CONFORMANCE_SYM)
        steps = [
            {"assert_ram": {"addr": "booted", "op": "==", "value": 1}},
            {"read_ram": ["presses", "sound_writes+1"]},
        ]
        out = resolve_symbols(steps, symbols)
        self.assertEqual(out[0]["assert_ram"]["addr"], hex(symbols["_booted"]))
        self.assertEqual(out[1]["read_ram"], [hex(symbols["_presses"]), hex(symbols["_sound_writes"] + 1)])

    def test_unknown_symbol_is_an_error(self) -> None:
        with self.assertRaises(KeyError):
            resolve_symbols([{"read_ram": ["no_such_var"]}], load_symbols(CONFORMANCE_SYM))

    def test_every_ram_reference_in_the_plan_is_a_symbol_name(self) -> None:
        plan = load_yaml(PLAN)
        symbols = load_symbols(CONFORMANCE_SYM)
        seen = 0
        for step in plan["qa_script"]:
            refs = list(step.get("read_ram", []))
            if "assert_ram" in step:
                refs.append(step["assert_ram"]["addr"])
            for ref in refs:
                seen += 1
                self.assertIsInstance(ref, str)
                self.assertFalse(ref.lower().startswith("0x") or ref.isdigit(), ref)
                self.assertIn("_" + ref.partition("+")[0], symbols)
        self.assertGreaterEqual(seen, 5)
        resolve_symbols(plan["qa_script"], symbols)  # raises on any unresolved name


if __name__ == "__main__":
    unittest.main()
