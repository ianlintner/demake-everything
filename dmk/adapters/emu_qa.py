"""Adapter for the emu-qa Mesen2 headless emulator QA server."""
from __future__ import annotations

import json
import os
import urllib.error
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


CLIP_NAME = "qa-clip.mp4"


def is_valid_mp4(data: bytes) -> bool:
    """True for a non-empty ISO BMFF file: an `ftyp` box right after the 4-byte size.

    emu-qa answers 1-capture runs with a ~2.6 KB stub that has no `ftyp` box.
    """
    return len(data) > 12 and b"ftyp" in data[4:12]


def _save_clip(clip_url: str, dest: Path, result: dict[str, Any]) -> None:
    """Download the `record_mp4` clip; keep it only when it is a real MP4.

    A bad clip never leaves a `qa-clip.mp4` behind (a stale one is removed too);
    the reason goes to `result["clip_warning"]`.
    """
    try:
        with urllib.request.urlopen(clip_url, timeout=60) as r:
            data = r.read()
    except OSError as exc:  # URLError/HTTPError/timeouts are all OSError
        if isinstance(exc, urllib.error.HTTPError):
            exc.close()
        dest.unlink(missing_ok=True)
        result["clip_warning"] = f"clip download failed: {exc}"
        return
    if not is_valid_mp4(data):
        dest.unlink(missing_ok=True)
        result["clip_warning"] = (f"downloaded clip is not a valid MP4 ({len(data)} bytes, "
                                  "no ISO BMFF ftyp box); not saved")
        return
    dest.write_bytes(data)
    result["local_clip"] = dest.name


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

    if record_mp4 and result.get("mp4_url"):
        _save_clip(f"{emu_qa_url}{result['mp4_url']}", out_dir / CLIP_NAME, result)

    report_path = out_dir / "qa-report.json"
    report_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    result["local_report"] = str(report_path)
    return result
