"""Toolchain pin diagnostics: ``dmk doctor`` (SPEC-V2 section 6).

Checks are deliberately offline by default. ``--download`` is the only
network path and fetches into the user cache; ``--containers`` inspects
local images through docker/podman and never pulls.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from collections.abc import Mapping, Sequence
from typing import Any

from dmk.validator import load_yaml

PROBE_TIMEOUT_S = 10
QA_TIMEOUT_S = 5
PLACEHOLDER_VERSIONS = {"to-pin", "todo", "tbd", "none", "fake", "placeholder"}
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
WRONG = {"mismatch", "checksum-mismatch"}
NOT_INSTALLED = {"missing", "unpinned"}


def pin_complete(toolchain: Mapping[str, Any]) -> bool:
    """Whether a pack has a real pin (also used by the section 5 listing rule)."""
    version = toolchain.get("version")
    source = toolchain.get("source")
    if not isinstance(version, str) or not version or version.lower() in PLACEHOLDER_VERSIONS:
        return False
    if not isinstance(source, dict):
        return False
    url = source.get("url")
    sha = source.get("sha256")
    return (isinstance(url, str) and url.startswith("https://")
            and isinstance(sha, str) and bool(SHA_RE.match(sha))
            and not set(sha) <= {"0"})


def _cache_path(url: str) -> Path:
    root = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    name = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16] + "-" + Path(
        urllib.parse.urlparse(url).path).name
    return root / "dmk" / "toolchains" / name


def fetch_release(url: str) -> Path:
    """Download a pinned release into the user cache and return its path."""
    dest = _cache_path(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file():
        with urllib.request.urlopen(url, timeout=PROBE_TIMEOUT_S) as response:
            dest.write_bytes(response.read())
    return dest


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _probe(toolchain: Mapping[str, Any], home: Path) -> tuple[str | None, bool]:
    """Version text and whether the probe could run at all."""
    command = toolchain.get("probe", {}).get("command", [])
    if not command:
        return None, False
    parts = [str(part) for part in command]
    if "/" in parts[0]:
        executable = home / parts[0]
        if not executable.is_file() or not os.access(executable, os.X_OK):
            return None, False
        parts[0] = str(executable)
    else:
        found = shutil_which(parts[0])
        if found is None:
            return None, False
        parts[0] = found
    try:
        proc = subprocess.run(parts, cwd=str(home), capture_output=True, text=True,
                              timeout=PROBE_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        # The probe exists but did not report a version: that is a mismatch,
        # not an absent toolchain (SPEC-V2 section 6, check 3).
        return None, True
    return proc.stdout + proc.stderr, True


def toolchain_status(toolchain: Mapping[str, Any], *, download: bool = False) -> str:
    """One of ok / unpinned / missing / mismatch / checksum-mismatch."""
    if not pin_complete(toolchain):
        return "unpinned"
    home_var = toolchain.get("home_env", "")
    home_value = os.environ.get(home_var, "") if home_var else ""
    home = Path(home_value).expanduser() if home_value else None
    if home is None or not home.is_dir():
        return "missing"
    output, ran = _probe(toolchain, home)
    if not ran:
        return "missing"
    pattern = toolchain.get("probe", {}).get("version_regex", "")
    try:
        found = re.search(str(pattern), output or "")
    except re.error:
        return "mismatch"
    if found is None or found.group(1) != toolchain["version"]:
        return "mismatch"
    if download:
        cached = fetch_release(toolchain["source"]["url"])
        if sha256_file(cached) != toolchain["source"]["sha256"]:
            return "checksum-mismatch"
    return "ok"


def inspect_image(runtime: str, image_ref: str) -> bool:
    """True when the image exists locally. No pull, no registry contact."""
    available = [name for name in ("docker", "podman") if shutil_which(name)]
    if runtime != "all":
        available = [name for name in available if name == runtime]
    for name in available:
        try:
            proc = subprocess.run([name, "image", "inspect", image_ref],
                                  capture_output=True, text=True, timeout=PROBE_TIMEOUT_S,
                                  check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0:
            return True
    return False


def shutil_which(name: str) -> str | None:
    import shutil
    return shutil.which(name)


def qa_reachable() -> bool:
    """TCP reachability of EMU_QA_URL, with a short timeout."""
    url = os.environ.get("EMU_QA_URL", "")
    if not url:
        return False
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    if not host:
        return False
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=QA_TIMEOUT_S):
            return True
    except OSError:
        return False


def check_pack(platform_path: Path, *, download: bool = False,
               containers: bool = False) -> dict[str, Any]:
    platform = load_yaml(platform_path)
    toolchain = platform.get("toolchain", {}) or {}
    status = toolchain_status(toolchain, download=download)
    container = "not_applicable"
    if containers:
        pin = toolchain.get("container")
        if isinstance(pin, dict) and pin.get("image") and pin.get("digest"):
            ref = f"{pin['image']}@{pin['digest']}"
            container = "ok" if inspect_image("all", ref) else "missing"
    pack_label = str(platform_path.parent)
    try:
        pack_label = str(platform_path.parent.relative_to(Path.cwd()))
    except ValueError:
        pass
    return {
        "target": platform.get("id", platform_path.parent.name),
        "status": status,
        "version": toolchain.get("version"),
        "containers": container,
        "pack": pack_label,
    }


def exit_code(packs: Sequence[Mapping[str, Any]]) -> int:
    """Wrong pins beat absent toolchains (SPEC-V2 section 6)."""
    statuses = {p["status"] for p in packs}
    if statuses & WRONG:
        return 1
    if statuses & NOT_INSTALLED:
        return 2
    return 0


def doctor(targets_dir: Path, *, target: str | None = None, download: bool = False,
           containers: bool = False, qa: bool = False,
           as_json: bool = False, emit=print, eprint=None) -> int:
    """Run all checks and print the report. Returns the process exit code."""
    eprint = eprint or (lambda text: None)
    paths = sorted(targets_dir.glob("*/platform.yaml"))
    if target:
        paths = [p for p in paths if p.parent.name == target or
                 (load_yaml(p).get("id") == target)]
        if not paths:
            eprint(f"ERROR: target pack not found: {target}")
            return 2
    packs = [check_pack(p, download=download, containers=containers) for p in paths]
    qa_status = "not_checked"
    if qa:
        qa_status = "reachable" if qa_reachable() else "unreachable"
    code = exit_code(packs)
    if as_json:
        emit(json.dumps({"packs": packs, "qa": qa_status, "exit_code": code}, indent=2))
    else:
        for pack in packs:
            line = (f"{pack['target']:12s}  {pack['status']}"
                    f" (version={pack['version']}, containers={pack['containers']}, {pack['pack']})")
            emit(line)
        if qa:
            emit(f"QA endpoint: {qa_status}")
        emit(f"doctor exit code: {code}")
    return code
