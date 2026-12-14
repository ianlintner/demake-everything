"""Adapter for the emu-qa Mesen2 headless emulator QA server."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

import httpx

DEFAULT_EMU_QA_URL = os.environ.get("EMU_QA_URL", "http://localhost:8095").rstrip("/")


def load_symbols(sym_path: Path) -> dict[str, int]:
    """Parse a WLA-DX / RGBDS style `.sym` file ("BBAAAAAA name" or "BB:AAAA name")."""
    symbols: dict[str, int] = {}
    if not sym_path.is_file():
        return symbols
    for line in sym_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split(";", 1)[0].strip()
        parts = line.split()
        if len(parts) != 2 or line.startswith("["):
            continue
        addr_s, name = parts
        try:
            if ":" in addr_s:
                bank, off = addr_s.split(":", 1)
                addr = (int(bank, 16) << 16) | int(off, 16)
            else:
                addr = int(addr_s, 16)
        except ValueError:
            continue
        symbols.setdefault(name, addr)
    return symbols


def resolve_symbols(steps: list[dict[str, Any]], symbols: dict[str, int]) -> list[dict[str, Any]]:
    """Rewrite `sym`/`sym+N` RAM references in QA steps to absolute addresses.

    Lets plans assert on named game variables (e.g. `inv+1`) that move between builds.
    """
    def addr_of(ref: Any) -> Any:
        if not isinstance(ref, str) or ref.lower().startswith("0x") or ref.isdigit():
            return ref
        name, _, off = ref.partition("+")
        if name not in symbols and "_" + name in symbols:
            name = "_" + name  # C globals carry a leading underscore in GBDK symbol files
        if name not in symbols:
            raise KeyError(f"QA step references unknown symbol '{name}' (no entry in .sym file)")
        return hex(symbols[name] + (int(off, 0) if off else 0))

    out: list[dict[str, Any]] = []
    for step in steps:
        step = dict(step)
        if "read_ram" in step:
            step["read_ram"] = [addr_of(a) for a in step["read_ram"]]
        if "assert_ram" in step:
            spec = dict(step["assert_ram"])
            spec.setdefault("label", str(spec["addr"]))
            spec["addr"] = addr_of(spec["addr"])
            step["assert_ram"] = spec
        out.append(step)
    return out


def run_emu_qa(
    rom_path: Path,
    steps: list[dict[str, Any]],
    out_dir: Path,
    record_mp4: bool = False,
    emu_qa_url: str = DEFAULT_EMU_QA_URL,
) -> dict[str, Any]:
    """Upload a ROM and scripted step trace to emu-qa, saving report + contact sheet."""
    out_dir.mkdir(parents=True, exist_ok=True)
    steps = resolve_symbols(steps, load_symbols(rom_path.with_suffix(".sym")))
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
