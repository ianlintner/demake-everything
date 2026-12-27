"""`terminal` QA adapter for line_printer packs (ROADMAP B5, SPEC-V2 sections 4 and 5).

The pack's ``vm.mjs serve`` runs under the pinned toolchain and reports each character its device
takes. This module owns the clock: it timestamps every report on arrival, so the pack cannot vouch
for its own speed. Steps run in order (``type``, ``expect``, ``expect_bell``, ``reset``); ``expect``
sees only what the program printed since the last step consumed it, never the echo of typed keys.
``reset: true`` is a cold reset: the process ends and a new one gets nothing but the tape file.

``input`` and ``save`` are proved by a second, challenge run of the same script on a blank tape with
different keys: every text asserted for those probes must then be absent. Only the tape survives a
reset, so a ``save`` text that follows the earlier keys was punched and read back.

The pack's evidence is compared with hand-written files in ``<showcase>/expected/``.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import selectors
import statistics
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Mapping

from dmk import doctor, paths
from dmk.rules import timing
from dmk.rules.conformance import STEP_PROBES

WINDOW = 10            # characters; nine intervals. One complete window calibrates the rate.
TOLERANCE = 1.05       # SPEC-V2 section 4: more than 5 % too fast fails
MAX_SECONDS = 86400.0  # no rate, deadline or budget is larger than this
MAX_FILE = 1 << 20     # evidence and source files
MAX_MESSAGE = 1 << 18  # one protocol line from the program host
MAX_CHARS = 100_000    # characters one power-on may report
MAX_LINE = 40          # keys in one typed line, before Return
DEFAULT_STEP_S = 10.0
DEFAULT_SESSION_S = 600.0
# Files outside a pack whose behaviour its evidence depends on, relative to the pack directory.
SHARED_SOURCES = ("../../web/tty/device.js", "../../web/tty/pacing.js", "../../web/tty/charset.js",
                  "../../web/tty/package.json")
# The code that judges a run, keyed by repository path.
INTERPRETERS = {"dmk/adapters/terminal.py": Path(__file__), "dmk/rules/timing.py": Path(timing.__file__),
                "dmk/paths.py": Path(paths.__file__)}


def _frame_text(code: int) -> tuple[str | None, str]:
    """(event type, text) the device core produces for one code (web/tty/device.js, charset.js)."""
    controls = {0x07: ("bell", "\a"), 0x0A: ("line_feed", "\n"), 0x0D: ("carriage_return", "\r"),
                0x20: ("space", " ")}
    if code in controls:
        return controls[code]
    glyph = code - 0x20 if 0x60 <= code <= 0x7E else code
    return ("print", chr(glyph)) if 0x21 <= glyph <= 0x5F else (None, "")


class TerminalUnavailable(ValueError):
    """The pinned host is not installed; nothing was run and nothing may be recorded."""


class TerminalFailure(Exception):
    """A real run that did not meet the plan."""


def _positive(value: Any) -> bool:
    """A finite number above zero; NaN, infinity, booleans and text are not."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 < value <= MAX_SECONDS)


def _read(path: Path, root: Path) -> bytes:
    """A regular file of bounded size that really is inside ``root``."""
    real = paths.confined(path, root)
    if not real.is_file():
        raise FileNotFoundError(f"{path.name} is missing or not a regular file")
    with real.open("rb") as handle:
        data = handle.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError(f"{path.name} is longer than {MAX_FILE} bytes")
    return data


def shared_root(pack_dir: Path) -> Path:
    """The repository's own web/tty, the one place outside the pack a run may read.

    ValueError when it, or anything in it, is linked out: the program host imports from here, so
    check before starting it, whether to build or to serve.
    """
    root = pack_dir.resolve().parent.parent / "web" / "tty"
    if root.resolve() != root:
        raise ValueError("web/tty is a link; the shared sources must be inside the repository")
    try:
        paths.confined_tree(root)
    except ValueError as exc:
        raise ValueError(f"web/tty: {exc}") from None
    return root


def _artifact_names(plan: Mapping[str, Any], profile: str | None) -> list[tuple[str, str]]:
    """(kind, path relative to the showcase) of every artifact, for one profile."""
    return [(a["kind"], a["path"].replace("{profile}", profile) if profile else a["path"])
            for a in plan["artifacts"]]


def bound_files(pack_dir: Path, plan: Mapping[str, Any], profile: str | None = None) -> dict[str, str]:
    """Digest of everything a terminal result is evidence about.

    A missing file raises OSError; one that leaves its root or is too large raises ValueError.
    """
    conformance = pack_dir / "conformance"
    files = {name: (pack_dir / name, pack_dir) for name in ("platform.yaml", "build.sh", "vm.mjs")}
    if profile:
        files[f"profiles/{profile}.yaml"] = (pack_dir / "profiles" / f"{profile}.yaml", pack_dir)
    # Shared inputs are the one thing outside the pack: the repository's device core.
    shared = shared_root(pack_dir)
    files.update((name, (pack_dir / name, shared)) for name in SHARED_SOURCES)
    names = ["demake-plan.yaml", "source-spec.yaml"]
    for _, path in _artifact_names(plan, profile):
        names += [path, f"expected/{Path(path).name}"]
    src = paths.confined(conformance / "src", pack_dir)
    names += sorted(f"src/{p.name}" for p in src.iterdir() if p.is_symlink() or p.is_file())
    files.update((f"conformance/{name}", (conformance / name, conformance)) for name in names)
    files.update((name, (path, path.parent)) for name, path in INTERPRETERS.items())
    return {name: hashlib.sha256(_read(path, root)).hexdigest() for name, (path, root) in files.items()}


def validate_steps(script: list[Mapping[str, Any]]) -> list[str]:
    errors: list[str] = []
    if not isinstance(script, list) or not all(isinstance(step, Mapping) for step in script):
        return ["qa_script: must be a list of steps"]
    proofs: dict[str, set[tuple[int, str]]] = {"input": set(), "save": set()}
    power_on = 0
    typed = False  # in this power-on
    for index, step in enumerate(script):
        where = f"qa_script[{index}]"
        actions = [key for key in ("type", "expect", "expect_bell", "reset") if key in step]
        extra = set(step) - {"type", "expect", "expect_bell", "reset", "within_s", "probe"}
        if len(actions) != 1 or extra:
            errors.append(f"{where}: exactly one of type, expect, expect_bell, reset "
                          f"(got {sorted(map(str, step))})")
            continue
        if step.get("within_s") is not None and not _positive(step["within_s"]):
            errors.append(f"{where}.within_s: must be a finite positive number")
        probe = step.get("probe")
        if probe is not None and not isinstance(probe, str):
            errors.append(f"{where}.probe: must be a name")
            probe = None
        value = step[actions[0]]
        if actions[0] == "type":
            body = value[:-1] if isinstance(value, str) and value.endswith("\r") else None
            # Codes 32..126: lower case folds onto the device set.
            typed = True
            if body is None or len(body) > MAX_LINE or not all(" " <= c <= "~" for c in body):
                errors.append(f"{where}.type: one line of at most {MAX_LINE} keys ending in Return")
        elif actions[0] == "expect":
            if not isinstance(value, str) or not value.strip() or not all(" " <= c <= "_" for c in value):
                errors.append(f"{where}.expect: non-blank text of the device set")
            elif probe in proofs:
                proofs[probe].add((power_on, value))
                if probe == "save" and typed:
                    errors.append(f"{where}: a save text is asserted before anything is typed after "
                                  "the reset")
        elif value is not True:
            errors.append(f"{where}.{actions[0]}: must be true")
        elif actions[0] == "reset":
            power_on += 1
            typed = False
    # One value could be a literal in the program: input and read-back must each differ between two
    # assertions, and read-back must follow a reset.
    tagged = {step.get("probe") for step in script if isinstance(step.get("probe"), str)}
    for probe, seen in proofs.items():
        if probe == "save":
            seen = {(on, text) for on, text in seen if on > 0}
            enough = len({on for on, _ in seen}) > 1 and len({text for _, text in seen}) > 1
        else:
            enough = len({text for _, text in seen}) > 1
        if probe in tagged and not enough:
            errors.append(f"qa_script: the {probe} probe needs two different expected values"
                          + (" after two resets" if probe == "save" else ""))
    return errors


def check_rate(sessions: list[list[float]], cps: float) -> tuple[float | None, list[str]]:
    """Peak speed over any ten consecutive characters of each power-on, and why it is not acceptable."""
    if not any(len(stamps) >= WINDOW for stamps in sessions):
        return None, [f"timing: fewer than {WINDOW} characters in one power-on; cannot calibrate"]
    rates = [(WINDOW - 1) / (b - a) if b > a else float("inf")
             for stamps in sessions for a, b in zip(stamps, stamps[WINDOW - 1:])]
    peak = max(rates)
    if peak > cps * TOLERANCE:
        return peak, [f"timing: output faster than the device: {peak:.2f} char/s over ten characters "
                      f"(limit {cps * TOLERANCE:g})"]
    return peak, []


def node_executable(platform: Mapping[str, Any]) -> Path:
    """The pinned executable itself, or TerminalUnavailable. PATH is never searched."""
    toolchain = platform.get("toolchain", {})
    status = doctor.toolchain_status(toolchain)
    if status != "ok":
        raise TerminalUnavailable(
            f"pinned Node.js {toolchain.get('version')} is {status}; set {toolchain.get('home_env')} "
            "(see the pack's SOURCES.md)")
    home = doctor.resolve_home(toolchain)
    return (home / toolchain["probe"]["command"][0]).resolve()


class _Session:
    """One power-on of the program host."""

    def __init__(self, command: list[str]) -> None:
        self.started = time.monotonic()
        self.stderr = tempfile.TemporaryFile()
        # A bare environment: NODE_OPTIONS and friends must not reach the pinned host.
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self.stderr, env={})
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.proc.stdout, selectors.EVENT_READ)
        self.pending = b""
        self.printed = ""       # what the program printed; BEL marks a bell the device rang
        self.cursor = 0         # everything before this is stale
        self.first_key_at: int | None = None  # length of ``printed`` when the first line was typed
        self.stamps: list[float] = []
        self.state: str | None = None
        self.paper: str | None = None

    def pump(self, timeout: float) -> None:
        if not self.selector.select(min(max(timeout, 0), 60)):
            return
        chunk = os.read(self.proc.stdout.fileno(), 65536)
        arrived = time.monotonic()
        if not chunk:
            self.stderr.seek(max(self.stderr.seek(0, os.SEEK_END) - 4096, 0))
            detail = self.stderr.read().decode("utf-8", "replace").strip()[-300:]
            raise TerminalFailure(f"the program host exited early {detail}")
        *lines, self.pending = (self.pending + chunk).split(b"\n")
        if len(self.pending) > MAX_MESSAGE or any(len(line) > MAX_MESSAGE for line in lines):
            raise TerminalFailure("protocol: a line from the program host is too long")
        for line in lines:
            try:
                message = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                raise TerminalFailure("protocol: the program host sent something that is not JSON") from None
            self._take(message, arrived)

    def _take(self, message: Any, arrived: float) -> None:
        def require(ok: bool) -> None:
            if not ok:
                raise TerminalFailure("protocol: malformed message from the program host")

        require(isinstance(message, dict))
        kind = message.get("ev")
        if kind == "char":
            code, events, source = message.get("code"), message.get("events"), message.get("src")
            require(type(code) is int and 0 <= code < 0x80 and source in ("program", "key"))
            what, text = _frame_text(code)
            require(isinstance(events, list) and all(isinstance(e, dict) for e in events))
            require([e.get("type") for e in events] == ([what] if what else []))
            require(what != "print" or events[0].get("char") == text)
            self.stamps.append(arrived)  # one frame, one character time
            if len(self.stamps) > MAX_CHARS:
                raise TerminalFailure(f"protocol: more than {MAX_CHARS} characters in one power-on")
            if source == "program" or what == "bell":
                self.printed += text
        elif kind == "idle":
            require(message.get("state") in ("input", "halted"))
            self.state = message["state"]
        elif kind == "paper":
            text = message.get("text")
            require(isinstance(text, str) and all(ord(c) < 256 for c in text))
            self.paper = text
        elif kind == "error":
            raise TerminalFailure(f"program error: {str(message.get('message'))[:300]}")
        else:
            require(False)

    def find(self, text: str) -> bool:
        at = self.printed.find(text, self.cursor)
        if at < 0:
            return False
        self.cursor = at + len(text)
        return True

    def send(self, command: Mapping[str, Any]) -> None:
        self.state = None
        self.proc.stdin.write(json.dumps(command).encode() + b"\n")
        self.proc.stdin.flush()

    def close(self) -> None:
        self.proc.kill()
        self.proc.wait()
        self.selector.close()
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.stderr.close()


class _Run:
    def __init__(self, command: list[str], session_s: float) -> None:
        self.command = command
        self.session_s = session_s
        self.deadline = time.monotonic() + session_s
        self.sessions: list[_Session] = []
        self.papers: list[str] = []

    @property
    def current(self) -> _Session:
        return self.sessions[-1]

    def power_on(self) -> None:
        self.sessions.append(_Session(self.command))

    def wait(self, done, what: str, within: float, since: float | None = None) -> float:
        """Pump until ``done()``; seconds since ``since``. Both deadlines apply."""
        since = time.monotonic() if since is None else since
        limit = since + within
        while True:
            met = done()
            now = time.monotonic()
            if now > self.deadline:
                raise TerminalFailure(f"session budget of {self.session_s:g}s exceeded waiting for {what}")
            if met and now <= limit:
                return now - since
            if now >= limit:
                raise TerminalFailure(f"deadline: {what} not seen within {within:g}s")
            self.current.pump(min(limit, self.deadline) - now)

    def power_off(self) -> None:
        session = self.current
        self.wait(lambda: session.state is not None, "the program to finish printing", DEFAULT_STEP_S * 3)
        session.send({"finish": True})
        self.wait(lambda: session.paper is not None, "the paper", DEFAULT_STEP_S)
        self.papers.append(session.paper)
        session.close()


def _timing(plan: Mapping[str, Any], platform: Mapping[str, Any]) -> tuple[float, float | None, float]:
    """(characters per second, boot limit, session budget), each finite and positive."""
    device = platform.get("timing") or {}
    budget = plan.get("timing_budget") or {}
    for where, block, keys in (("timing", device, ("baud", "bits_per_char", "chars_per_second", "boot_seconds")),
                               ("timing_budget", budget, ("max_boot_seconds", "max_session_seconds"))):
        for key in keys:
            if block.get(key) is not None and not _positive(block[key]):
                raise TerminalFailure(f"{where}.{key}: must be a finite positive number")
    cps, errors = timing.effective_cps(device)  # the same derivation `dmk check` uses
    if errors or cps is None:
        raise TerminalFailure("; ".join(errors) or "timing.chars_per_second is not set and cannot be derived")
    boots = [v for v in (device.get("boot_seconds"), budget.get("max_boot_seconds")) if v is not None]
    return cps, min(boots, default=None), budget.get("max_session_seconds") or DEFAULT_SESSION_S


def _other_keys(line: str) -> str:
    """The same line with every letter and digit moved on by one."""
    def move(c: str) -> str:
        for first, size in (("0", 10), ("A", 26), ("a", 26)):
            if 0 <= ord(c) - ord(first) < size:
                return chr(ord(first) + (ord(c) - ord(first) + 1) % size)
        return c

    return "".join(map(move, line))


def _challenge(run: _Run, script: list[Mapping[str, Any]]) -> None:
    """Replay the script with different keys and fail if an input or save text survives."""
    claims: list[tuple[str, str, int]] = []
    run.power_on()
    for step in script:
        session = run.current
        if "type" in step:
            run.wait(lambda: session.state == "input", "the program to ask for input",
                     step.get("within_s", DEFAULT_STEP_S * 3))
            if session.first_key_at is None:
                session.first_key_at = len(session.printed)
            session.send({"type": _other_keys(step["type"])})
        elif "reset" in step:
            run.power_off()
            run.power_on()
        elif step.get("probe") in ("input", "save") and "expect" in step:
            claims.append((step["probe"], step["expect"], len(run.sessions) - 1))
    run.power_off()
    for probe, text, power_on in claims:
        session = run.sessions[power_on]
        # A save text was asserted before any key of that power-on; only that part counts.
        seen = session.printed[:session.first_key_at] if probe == "save" else session.printed
        if text in seen:
            raise TerminalFailure(f"{probe}: '{text}' does not depend on the typed keys; "
                                  "it was printed again after different ones")


def _drive(run: _Run, script: list[Mapping[str, Any]], boot_limit: float | None) -> float | None:
    boot_seconds = None
    run.power_on()
    for step in script:
        session = run.current
        within = step.get("within_s", DEFAULT_STEP_S)
        if "type" in step:
            run.wait(lambda: session.state == "input", "the program to ask for input",
                     step.get("within_s", DEFAULT_STEP_S * 3))
            session.cursor = len(session.printed)
            session.send({"type": step["type"]})
        elif "reset" in step:
            run.power_off()
            run.power_on()
        else:
            text = "\a" if "expect_bell" in step else step["expect"]
            what = "expect_bell (bell)" if "expect_bell" in step else f"expect '{step['expect']}'"
            since = None
            if boot_seconds is None:  # the first assertion is the boot: timed from power-on
                since = session.started
                within = min(within, boot_limit) if boot_limit is not None else within
            elapsed = run.wait(lambda: session.find(text), what, within, since)
            if boot_seconds is None:
                boot_seconds = elapsed
    run.power_off()
    return boot_seconds


def _compare(showcase: Path, plan: Mapping[str, Any], profile: str | None,
             actual: Mapping[str, bytes]) -> None:
    for kind, name in _artifact_names(plan, profile):
        label = "tape" if kind == "paper_tape" else kind
        built = showcase / name
        expected = showcase / "expected" / built.name
        for path, what in ((expected, "expected evidence"), (built, "built artifact")):
            try:
                data = _read(path, showcase)
            except FileNotFoundError:
                raise TerminalFailure(f"{label}: {what} {path.name} is missing") from None
            if data != actual.get(kind):
                raise TerminalFailure(f"{label}: the live run differs from the {what} {path.name}")


def run_terminal(pack_dir: Path, showcase: Path, plan: Mapping[str, Any],
                 platform: Mapping[str, Any], profile: str | None = None) -> dict[str, Any]:
    """Run the plan against the pack's program host and report one verdict for the whole run.

    Raises TerminalUnavailable when the pinned host is absent. Every other shortfall is a report with
    ``ok`` false, in which no probe passes.
    """
    script = plan.get("qa_script", [])
    node = node_executable(platform)
    report: dict[str, Any] = {
        "ok": False, "error": None, "run_id": f"tty-{uuid.uuid4().hex}",
        "boot_seconds": None, "peak_cps": None, "sustained_cps": None, "samples": 0,
        "session_seconds": None, "transcript_sha256": None, "tape_sha256": None,
    }
    report["probes"] = {}
    started = time.monotonic()
    try:
        errors = validate_steps(script)
        if errors:
            raise TerminalFailure("; ".join(errors))
        tagged = {step.get("probe") for step in script}
        report["probes"] = {probe: "fail" for probe in STEP_PROBES if probe in tagged}
        cps, boot_limit, session_s = _timing(plan, platform)
        # Refuse to run a source or compare evidence that lives somewhere else.
        sources = paths.confined(showcase / "src", showcase)
        for path in sources.iterdir():
            paths.confined(path, showcase)
        for _, name in _artifact_names(plan, profile):
            paths.confined(showcase / name, showcase)
            paths.confined(showcase / "expected" / Path(name).name, showcase)
        shared = shared_root(pack_dir)
        for name in SHARED_SOURCES:
            paths.confined(pack_dir / name, shared)
        host = [str(node), str(paths.confined(pack_dir / "vm.mjs", pack_dir)), "serve", str(sources)]
        with tempfile.TemporaryDirectory() as tmp:
            tape = Path(tmp) / "session.tape"
            run = _Run([*host, str(tape)], session_s)
            try:
                report["boot_seconds"] = _drive(run, script, boot_limit)
            finally:
                for session in run.sessions:
                    session.close()
                stamps = [session.stamps for session in run.sessions]
                report["samples"] = sum(map(len, stamps))
            actual = {"transcript": "".join(run.papers).encode("latin-1"),
                      "paper_tape": _read(tape, Path(tmp)) if tape.exists() else b""}
        report["transcript_sha256"] = hashlib.sha256(actual["transcript"]).hexdigest()
        report["tape_sha256"] = hashlib.sha256(actual["paper_tape"]).hexdigest()
        peak, errors = check_rate(stamps, cps)
        report["peak_cps"] = None if peak is None or math.isinf(peak) else round(peak, 3)
        if errors:
            raise TerminalFailure("; ".join(errors))
        report["sustained_cps"] = round(statistics.median(
            (WINDOW - 1) / (b - a) for s in stamps for a, b in zip(s, s[WINDOW - 1:])), 3)
        _compare(showcase, plan, profile, actual)
        if tagged & {"input", "save"}:
            with tempfile.TemporaryDirectory() as tmp:
                again = _Run([*host, str(Path(tmp) / "session.tape")], session_s)
                try:
                    _challenge(again, script)
                finally:
                    for session in again.sessions:
                        session.close()
        report["ok"] = True
        report["probes"] = dict.fromkeys(report["probes"], "pass")
    except (TerminalFailure, OSError, ValueError) as exc:
        report["error"] = str(exc) or type(exc).__name__
    report["session_seconds"] = round(time.monotonic() - started, 3)
    if report["boot_seconds"] is not None:
        report["boot_seconds"] = round(report["boot_seconds"], 3)
    return report
