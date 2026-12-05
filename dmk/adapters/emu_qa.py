"""Adapter for the emu-qa Mesen2 headless emulator QA server."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

import httpx

DEFAULT_EMU_QA_URL = os.environ.get("EMU_QA_URL", "http://localhost:8095").rstrip("/")


def run_emu_qa(
    rom_path: Path,
    steps: list[dict[str, Any]],
    out_dir: Path,
    record_mp4: bool = False,
    emu_qa_url: str = DEFAULT_EMU_QA_URL,
) -> dict[str, Any]:
    """Upload a ROM and scripted step trace to emu-qa, saving report + contact sheet."""
    out_dir.mkdir(parents=True, exist_ok=True)
    endpoint = f"{emu_qa_url}/api/run" if steps else f"{emu_qa_url}/api/smoke"
    data: dict[str, str] = {"record_mp4": str(record_mp4).lower()}
    if steps:
        data["steps_json"] = json.dumps(steps)

    with httpx.Client(timeout=httpx.Timeout(180.0, connect=5.0)) as client, rom_path.open("rb") as fh:
        resp = client.post(
            endpoint,
            files={"rom": (rom_path.name, fh, "application/octet-stream")},
            data=data,
        )
        resp.raise_for_status()
        result = resp.json()

    sheet_local: Path | None = None
    if result.get("contact_sheet_url"):
        sheet_url = f"{emu_qa_url}{result['contact_sheet_url']}"
        sheet_local = out_dir / "qa-contact-sheet.png"
        with urllib.request.urlopen(sheet_url, timeout=30) as r:
            sheet_local.write_bytes(r.read())
        result["local_contact_sheet"] = sheet_local.name

    report_path = out_dir / "qa-report.json"
    report_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    result["local_report"] = str(report_path)
    return result
