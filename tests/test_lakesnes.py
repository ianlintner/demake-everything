"""Checks for the vendored LakeSnes WebAssembly core (license, manifest, wasm)."""
from __future__ import annotations

import hashlib
import json
import os
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VENDOR = REPO / "web" / "vendor"
TOOLS = REPO / "tools" / "lakesnes"
PIN = "9db90b86e46a377609305e298dd92d71cd1d4c8a"
FORBIDDEN_SHA1 = "97e352553e94242ae823547cd853eecda55c20f0"
WINDOW = 64


def _need(path: Path) -> Path:
    if not path.is_file():
        raise AssertionError(f"missing required file: {path.relative_to(REPO)}")
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(_need(path).read_bytes()).hexdigest()


def _has_forbidden_window(data: bytes) -> bool:
    for i in range(0, len(data) - WINDOW + 1):
        if hashlib.sha1(data[i : i + WINDOW]).hexdigest() == FORBIDDEN_SHA1:
            return True
    return False


class TestLakeSnesLicense(unittest.TestCase):
    def test_license_is_upstream_mit_followed_by_modification_note(self) -> None:
        text = _need(VENDOR / "LICENSE.lakesnes").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("MIT License"), text[:40])
        self.assertIn("Copyright (c) 2021-2023 angelo_wf and contributors", text)
        self.assertIn("THE SOFTWARE IS PROVIDED \"AS IS\"", text)
        body_end = text.index("OTHER DEALINGS IN THE\nSOFTWARE.")
        note = text[body_end:]
        self.assertIn("Modification", note)
        self.assertIn(PIN, note)
        self.assertIn("boot", note.lower())


class TestLakeSnesManifest(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads(_need(VENDOR / "lakesnes.build.json").read_text(encoding="utf-8"))

    def test_pin_and_toolchain(self) -> None:
        m = self.manifest
        self.assertEqual(m["upstream"]["sha"], PIN)
        self.assertIn("LakeSnes", m["upstream"]["repo"])
        self.assertEqual(m["upstream"]["license"], "MIT")
        self.assertEqual(m["emsdk"]["image"], "docker.io/emscripten/emsdk")
        self.assertEqual(m["emsdk"]["version"], "3.1.74")

    def test_flags_are_complete_and_sdl_free(self) -> None:
        flags = self.manifest["compiler_flags"]
        self.assertIsInstance(flags, list)
        self.assertIn("-O3", flags)
        self.assertFalse([f for f in flags if "SDL" in f.upper()], flags)
        self.assertEqual(self.manifest["sources"][-1], "shim.c")
        self.assertFalse([s for s in self.manifest["sources"] if s.endswith("main.c")])

    def test_output_hashes_match_files_and_two_builds_agree(self) -> None:
        outs = self.manifest["outputs"]
        for name in ("lakesnes.js", "lakesnes.wasm"):
            self.assertEqual(outs[name]["sha256"], _sha256(VENDOR / name), name)
            self.assertEqual(outs[name]["bytes"], _need(VENDOR / name).stat().st_size, name)
        builds = self.manifest["builds"]
        self.assertEqual(len(builds), 2)
        self.assertEqual(builds[0], builds[1])
        self.assertEqual(builds[0]["lakesnes.wasm"], outs["lakesnes.wasm"]["sha256"])

    def test_patch_provenance(self) -> None:
        patches = self.manifest["patches"]
        self.assertTrue(patches)
        for p in patches:
            self.assertEqual(p["sha256"], _sha256(REPO / p["path"]), p["path"])
            self.assertEqual(p["license"], "MIT")
        ipl = [p for p in patches if "ipl" in p["path"]][0]
        self.assertEqual(ipl["protocol_url"], "https://snes.nesdev.org/wiki/Booting_the_SPC700")
        self.assertIn("boot_rom_removal", self.manifest)
        self.assertEqual(self.manifest["boot_rom_removal"]["symbol"], "bootRom")


class TestLakeSnesWasm(unittest.TestCase):
    def test_wasm_header_and_exports(self) -> None:
        data = _need(VENDOR / "lakesnes.wasm").read_bytes()
        self.assertEqual(data[:4], b"\x00asm")
        for name in (b"ls_create", b"ls_load_rom", b"ls_reset", b"ls_frame",
                     b"ls_video", b"ls_audio", b"ls_button",
                     b"ls_battery_read", b"ls_battery_write"):
            self.assertIn(name, data)
        self.assertTrue(_need(VENDOR / "lakesnes.js").stat().st_size > 1000)

    def test_original_boot_bytes_absent_from_wasm(self) -> None:
        self.assertFalse(_has_forbidden_window(_need(VENDOR / "lakesnes.wasm").read_bytes()))

    def test_original_boot_bytes_absent_from_every_tool_file(self) -> None:
        count = 0
        for root, _dirs, files in os.walk(TOOLS):
            for f in files:
                count += 1
                self.assertFalse(_has_forbidden_window((Path(root) / f).read_bytes()), f)
        self.assertGreater(count, 0)


if __name__ == "__main__":
    unittest.main()
