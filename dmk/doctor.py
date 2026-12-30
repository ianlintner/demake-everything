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
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from collections.abc import Mapping, Sequence
from typing import Any

from dmk.paths import confined_tree
from dmk.validator import load_yaml

PROBE_TIMEOUT_S = 10
QA_TIMEOUT_S = 5
MAX_RELEASE_BYTES = 512 * 1024 * 1024
PLACEHOLDER_VERSIONS = {"to-pin", "todo", "tbd", "none", "fake", "placeholder"}
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
WRONG = {"mismatch", "checksum-mismatch"}
NOT_INSTALLED = {"missing", "unpinned"}


class FetchError(Exception):
    """A pinned release could not be fetched or verified."""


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


def _under_home(home: Path, relative: str) -> Path | None:
    """Resolve a pack-declared relative path, confining it to home.

    Both the lexical and the resolved paths are checked: a symlink inside
    home must not escape to an arbitrary host directory.
    """
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        return None
    try:
        root = home.resolve()
        path = (root / rel).resolve()
        path.relative_to(root)
    except (OSError, ValueError):
        return None
    return path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_release(url: str, *, expected_sha256: str | None = None) -> Path:
    """Download a pinned release into the user cache and return its path.

    A cached file whose digest does not match the pin is discarded and
    fetched again; each writer streams into its own temporary file, so
    concurrent callers cannot share a partially written destination.
    """
    dest = _cache_path(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and (expected_sha256 is None
                           or sha256_file(dest) == expected_sha256):
        return dest
    digest = hashlib.sha256()
    temp_name: str | None = None
    try:
        with urllib.request.urlopen(url, timeout=PROBE_TIMEOUT_S) as response:
            with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=dest.name + ".",
                                             suffix=".part", delete=False) as temp:
                temp_name = temp.name
                size = 0
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_RELEASE_BYTES:
                        raise FetchError(f"release exceeds size cap: {url}")
                    digest.update(chunk)
                    temp.write(chunk)
        actual = digest.hexdigest()
        if expected_sha256 is not None and actual != expected_sha256:
            raise FetchError(f"checksum mismatch fetching {url}: {actual}")
        os.replace(temp_name, dest)
        temp_name = None
    except FetchError:
        raise
    except Exception as exc:  # URLError, HTTPError, timeout, socket errors
        raise FetchError(f"cannot fetch {url}: {exc}") from exc
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
    return dest


def _probe(toolchain: Mapping[str, Any], home: Path) -> tuple[str | None, bool]:
    """Version text and whether the probe could run at all."""
    probe = toolchain.get("probe")
    if not isinstance(probe, Mapping):
        return None, False
    command = probe.get("command", [])
    if not isinstance(command, Sequence) or isinstance(command, (str, bytes)) or not command:
        return None, False
    # Optional pinned artifact under home: a host utility such as `cat` is
    # always installed, so the toolchain is only installed when its file is.
    artifact = probe.get("file")
    if artifact:
        if not isinstance(artifact, str):
            return None, False
        path = _under_home(home, artifact)
        if path is None or not path.is_file():
            return None, False
    # Utility-based probes must also prove the real compiler is installed:
    # reading a version file with `cat` does not make a toolchain available.
    requires = probe.get("requires", [])
    if isinstance(requires, (str, bytes)) or not isinstance(requires, Sequence):
        return None, False
    for name in requires:
        if not isinstance(name, str):
            return None, False
        binary = _under_home(home, name)
        if binary is None or not binary.is_file() or not os.access(binary, os.X_OK):
            return None, False
    parts = [str(part) for part in command]
    if "/" in parts[0]:
        executable = _under_home(home, parts[0])
        if executable is None or not executable.is_file() or not os.access(executable, os.X_OK):
            return None, False
        parts[0] = str(executable)
    else:
        found = shutil_which(parts[0])
        if found is None:
            return None, False
        parts[0] = found
    try:
        # NODE_* and OPENSSL_CONF change what a Node.js host does before it prints its version.
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("NODE_") and k != "OPENSSL_CONF"}
        proc = subprocess.run(parts, cwd=str(home), capture_output=True, text=True, env=env,
                              timeout=PROBE_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        # The probe exists but did not report a version: that is a mismatch,
        # not an absent toolchain (SPEC-V2 section 6, check 3).
        return None, True
    return proc.stdout + proc.stderr, True


def resolve_home(toolchain: Mapping[str, Any]) -> Path | None:
    """Home directory for a pack, matching each build.sh's implicit default.

    Build scripts fall back to ``$HOME/.local/share/<family>`` when the pack's
    home variable is unset; the doctor and the build gate must look at the
    same directory, or an unset variable could bypass the gate entirely.
    """
    home_var = toolchain.get("home_env")
    if not isinstance(home_var, str) or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", home_var):
        return None
    value = os.environ.get(home_var, "")
    if value:
        return Path(value).expanduser()
    family = {
        "GBDK_HOME": "gbdk",
        "PVSNESLIB_HOME": "pvsneslib",
    }.get(home_var)
    if not family:
        return None
    base = os.environ.get("HOME", "")
    return (Path(base) / ".local" / "share" / family) if base else None


def toolchain_status(toolchain: Mapping[str, Any], *, download: bool = False,
                     _home_override: Path | None = None,
                     errors: list[str] | None = None) -> str:
    """One of ok / unpinned / missing / mismatch / checksum-mismatch."""
    if not pin_complete(toolchain):
        return "unpinned"
    home = _home_override or resolve_home(toolchain)
    if home is None or not home.is_dir():
        return "missing"
    output, ran = _probe(toolchain, home)
    if not ran:
        return "missing"
    probe = toolchain.get("probe")
    pattern = str(probe.get("version_regex", "")) if isinstance(probe, Mapping) else ""
    try:
        found = re.search(pattern, output or "")
    except re.error:
        return "mismatch"
    if found is None or found.re.groups < 1 or found.group(1) != toolchain["version"]:
        return "mismatch"
    if download:
        source = toolchain["source"]
        try:
            cached = fetch_release(source["url"],
                                   expected_sha256=source["sha256"])
        except (FetchError, OSError) as exc:
            if errors is not None:
                errors.append(str(exc))
            return "checksum-mismatch"
        if sha256_file(cached) != source["sha256"]:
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
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False
    try:
        with socket.create_connection((host, port), timeout=QA_TIMEOUT_S):
            return True
    except OSError:
        return False


def check_pack(platform_path: Path, *, download: bool = False,
               containers: bool = False,
               errors: list[str] | None = None) -> dict[str, Any]:
    platform = load_yaml(platform_path)
    toolchain = platform.get("toolchain", {}) or {}
    if not isinstance(toolchain, Mapping):
        toolchain = {}
    status = toolchain_status(toolchain, download=download, errors=errors)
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
    paths, unsafe = [], {}
    for path in sorted(targets_dir.glob("*/platform.yaml")):
        try:
            confined_tree(path.parent)  # before the pack is read or its probe run
            paths.append(path)
        except ValueError as exc:
            unsafe[path.parent.name] = str(exc)
    if target:
        paths = [p for p in paths if p.parent.name == target or
                 (load_yaml(p).get("id") == target)]
        unsafe = {k: v for k, v in unsafe.items() if k == target}
    if unsafe:
        errors = [f"{name}: {why}" for name, why in unsafe.items()]
        for error in errors:
            eprint(f"ERROR: {error}")
        if as_json:
            emit(json.dumps({"packs": [], "qa": "not_checked", "exit_code": 1,
                             "errors": errors}, indent=2))
        return 1
    if target:
        if not paths:
            eprint(f"ERROR: target pack not found: {target}")
            return 2
    errors: list[str] = []
    packs = [check_pack(p, download=download, containers=containers, errors=errors)
             for p in paths]
    qa_status = "not_checked"
    if qa:
        qa_status = "reachable" if qa_reachable() else "unreachable"
    code = exit_code(packs)
    if as_json:
        emit(json.dumps({"packs": packs, "qa": qa_status, "exit_code": code,
                         "errors": errors}, indent=2))
    else:
        for pack in packs:
            line = (f"{pack['target']:12s}  {pack['status']}"
                    f" (version={pack['version']}, containers={pack['containers']}, {pack['pack']})")
            emit(line)
        if qa:
            emit(f"QA endpoint: {qa_status}")
        emit(f"doctor exit code: {code}")
    for message in errors:
        eprint(f"ERROR: {message}")
    return code
