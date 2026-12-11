"""Pin the three committed ROMs and exercise them through the v2 verifier interface."""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from dmk.verifiers import get_verifier

REPO_ROOT = Path(__file__).resolve().parent.parent

PINNED_ROMS = {
    "showcases/agent-chat-gb/build/agent-chat-89.gb": (
        "5dc0c6f2a4b7e706c3f3814a1976d1e65584f193670a5dc5608b6cde27bb8c9f",
        "gb_dmg", "gb-dmg", 32,
    ),
    "showcases/blockcraft-gb/build/blockcraft-89.gb": (
        "76a7ac0c8cc996c94e149600a8eccaa2b0578a84952cd518bf3356e8b87d9945",
        "gb_dmg", "gb-dmg", 32,
    ),
    "showcases/blockcraft-snes/build/blockcraft-93.sfc": (
        "458d708f0559373c2f9e54becde0b8fca965fb69f39321423306ff69b56c6474",
        "snes_lorom", "snes-lorom", 256,
    ),
}


class TestRomFixity(unittest.TestCase):
    def test_roms_unchanged_and_verify(self) -> None:
        for rel, (digest, verifier_id, _fmt, max_kb) in PINNED_ROMS.items():
            with self.subTest(rom=rel):
                path = REPO_ROOT / rel
                self.assertTrue(path.is_file(), f"missing {path}")
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                self.assertEqual(actual, digest, f"{rel} changed")
                verifier = get_verifier(verifier_id)
                result = verifier.verify(path, {"max_kb": max_kb}, {})
                self.assertEqual(result.errors, [], result.errors)
                self.assertEqual(result.facts["size_kb"], path.stat().st_size / 1024.0)
                self.assertIn("summary", result.facts)


if __name__ == "__main__":
    unittest.main()
