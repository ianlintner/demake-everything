"""`dmk web` must vendor the LakeSnes core into the generated site and ignore scratch."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from dmk.validator import REPO_ROOT
from dmk.web import build_web_showcase

VENDORED = ("lakesnes.js", "lakesnes.wasm", "LICENSE.lakesnes", "lakesnes.build.json")


class TestSiteVendoring(unittest.TestCase):
    def test_site_contains_byte_identical_vendored_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            build_web_showcase(out)
            for name in VENDORED:
                self.assertEqual(
                    (out / "vendor" / name).read_bytes(),
                    (REPO_ROOT / "web" / "vendor" / name).read_bytes(),
                    name,
                )

    def test_scratch_and_worktree_dirs_are_not_copied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "web"
            shutil.copytree(REPO_ROOT / "web", src)
            for junk in (".scratch", ".worktrees", "__pycache__"):
                (src / junk).mkdir()
                (src / junk / "junk.txt").write_text("x", encoding="utf-8")
                (src / "vendor" / junk).mkdir()
                (src / "vendor" / junk / "junk.txt").write_text("x", encoding="utf-8")
            out = Path(tmp) / "site"
            build_web_showcase(out, web_src_dir=src)
            self.assertEqual(sorted(p.name for p in out.rglob("junk.txt")), [])

    def test_missing_vendored_core_fails_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "web"
            shutil.copytree(REPO_ROOT / "web", src)
            (src / "vendor" / "lakesnes.wasm").unlink()
            with self.assertRaises(ValueError) as ctx:
                build_web_showcase(Path(tmp) / "site", web_src_dir=src)
            self.assertIn("lakesnes.wasm", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
