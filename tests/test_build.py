"""End-to-end `dmk build` through the v2 verifier interface, on a scratch pack."""
from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import yaml

import dmk.cli as cli
import dmk.validator as validator

REPO_ROOT = Path(__file__).resolve().parent.parent
ROM = REPO_ROOT / "showcases" / "agent-chat-gb" / "build" / "agent-chat-89.gb"


class TestBuildVerifierLoop(unittest.TestCase):
    def test_build_selects_platform_verifier_and_merges_budget(self) -> None:
        old_targets = validator.TARGETS_DIR
        old_cli_targets = cli.TARGETS_DIR
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                targets = root / "targets"
                targets.mkdir()
                pack = targets / "gameboy"
                shutil.copytree(REPO_ROOT / "targets" / "gameboy", pack)
                showcase = root / "showcase"
                shutil.copytree(
                    REPO_ROOT / "showcases" / "agent-chat-gb", showcase,
                    ignore=shutil.ignore_patterns("qa", "build"),
                )
                validator.TARGETS_DIR = targets
                cli.TARGETS_DIR = targets

                script = pack / "build.sh"
                script.write_text("#!/usr/bin/env bash\ncp " + str(ROM) + ' "$2"\n')
                script.chmod(0o755)
                platform_path = pack / "platform.yaml"
                platform = yaml.safe_load(platform_path.read_text(encoding="utf-8"))
                # Widen the platform limit: the effective budget must come from the plan.
                platform["artifacts"][0]["limits"]["max_kb"] = 64
                platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")

                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["build", str(showcase)])
                text = out.getvalue()
                self.assertEqual(code, 0, text)
                self.assertIn("BUILD OK:", text)
                self.assertIn("DMG header & checksums verified", text)
                self.assertIn("32.0 KB", text)
                built = showcase / "build" / "agent-chat-89.gb"
                self.assertEqual(built.read_bytes(), ROM.read_bytes())

                # Swapping only the platform verifier changes the check, proving selection
                # is data-driven and not keyed off target_id.
                platform["artifacts"][0]["verifier"] = "size_only"
                platform_path.write_text(yaml.safe_dump(platform, sort_keys=False), encoding="utf-8")
                out = io.StringIO()
                with redirect_stdout(out):
                    code = cli.main(["build", str(showcase)])
                self.assertEqual(code, 0, out.getvalue())
                self.assertIn("size checked", out.getvalue())
        finally:
            validator.TARGETS_DIR = old_targets
            cli.TARGETS_DIR = old_cli_targets


if __name__ == "__main__":
    unittest.main()
