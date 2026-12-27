"""`terminal` QA adapter for line_printer packs (ROADMAP B5, SPEC-V2 sections 4 and 5).

The pack's ``vm.mjs serve`` runs under the pinned toolchain and reports each character its device
takes. This module owns the clock: it timestamps every report on arrival, so the pack cannot vouch
for its own speed. Steps run in order (``type``, ``expect``, ``expect_bell``, ``reset``); ``expect``
sees only what the program printed since the last step consumed it, never the echo of typed keys.
``reset: true`` is a cold reset: the process ends and a new one gets nothing but the tape file.

The pack's evidence is compared with hand-written files in ``<showcase>/expected/``.
"""
from __future__ import annotations

import hashlib
import json
import os
import selectors
import statistics
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Mapping

from dmk import doctor
from dmk.rules.conformance import STEP_PROBES

WINDOW = 10            # characters; nine intervals
TOLERANCE = 1.05       # SPEC-V2 section 4: more than 5 % too fast fails
MIN_SAMPLES = 30       # one power-on at least this long calibrates the measured rate
MAX_LINE = 40          # keys in one typed line, before Return
DEFAULT_STEP_S = 10.0
DEFAULT_SESSION_S = 600.0
# Files outside a pack whose behaviour its evidence depends on, relative to the pack directory.
SHARED_SOURCES = ("../../web/tty/device.js", "../../web/tty/pacing.js", "../../web/tty/charset.js")


class TerminalUnavailable(ValueError):
    """The pinned host is not installed; nothing was run and nothing may be recorded."""


class TerminalFailure(Exception):
    """A real run that did not meet the plan."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bound_files(pack_dir: Path, plan: Mapping[str, Any]) -> dict[str, str]:
    """Digest of everything a terminal result is evidence about. A missing file raises."""
    names = ["platform.yaml", "build.sh", "vm.mjs", "conformance/demake-plan.yaml",
             "conformance/source-spec.yaml", *SHARED_SOURCES]
    for artifact in plan["artifacts"]:
        names.append(f"conformance/{artifact['path']}")
        names.append(f"conformance/expected/{Path(artifact['path']).name}")
    names += sorted(f"conformance/src/{p.name}" for p in (pack_dir / "conformance" / "src").iterdir()
                    if p.is_file())
    return {name: _sha256(pack_dir / name) for name in names}


def validate_steps(script: list[Mapping[str, Any]]) -> list[str]:
    errors: list[str] = []
    for index, step in enumerate(script):
        where = f"qa_script[{index}]"
        actions = [key for key in ("type", "expect", "expect_bell", "reset") if key in step]
        extra = set(step) - {"type", "expect", "expect_bell", "reset", "within_s", "probe"}
        if len(actions) != 1 or extra:
            errors.append(f"{where}: exactly one of type, expect, expect_bell, reset (got {sorted(step)})")
            continue
        within = step.get("within_s")
        if within is not None and (isinstance(within, bool) or not isinstance(within, (int, float))
                                   or not within > 0):
            errors.append(f"{where}.within_s: must be a positive number")
        value = step[actions[0]]
        if actions[0] == "type":
            body = value[:-1] if isinstance(value, str) and value.endswith("\r") else None
            # Codes 32..126: lower case folds onto the device set.
            if body is None or len(body) > MAX_LINE or not all(" " <= c <= "~" for c in body):
                errors.append(f"{where}.type: one line of at most {MAX_LINE} keys ending in Return")
        elif actions[0] == "expect":
            if not isinstance(value, str) or not value.strip() or not all(" " <= c <= "_" for c in value):
                errors.append(f"{where}.expect: non-blank text of the device set")
        elif value is not True:
            errors.append(f"{where}.{actions[0]}: must be true")
    return errors


def check_rate(sessions: list[list[float]], cps: float) -> tuple[float | None, list[str]]:
    """Peak speed over any ten consecutive characters of each power-on, and why it is not acceptable."""
    if not any(len(stamps) >= MIN_SAMPLES for stamps in sessions):
        return None, [f"timing: fewer than {MIN_SAMPLES} characters in one power-on; cannot calibrate"]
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
        self.stamps: list[float] = []
        self.state: str | None = None
        self.paper: str | None = None

    def pump(self, timeout: float) -> None:
        if not self.selector.select(max(timeout, 0)):
            return
        chunk = os.read(self.proc.stdout.fileno(), 65536)
        arrived = time.monotonic()
        if not chunk:
            self.stderr.seek(0)
            detail = self.stderr.read().decode("utf-8", "replace").strip()[-300:]
            raise TerminalFailure(f"the program host exited early {detail}")
        *lines, self.pending = (self.pending + chunk).split(b"\n")
        for line in lines:
            self._take(json.loads(line), arrived)

    def _take(self, message: Mapping[str, Any], arrived: float) -> None:
        kind = message["ev"]
        if kind == "char":
            self.stamps.append(arrived)
            for event in message["events"]:
                if event["type"] == "bell":
                    text = "\a"
                elif message["src"] != "program":
                    continue
                elif event["type"] == "print":
                    text = event["char"]
                else:
                    text = {"space": " ", "line_feed": "\n", "carriage_return": "\r"}[event["type"]]
                self.printed += text
        elif kind == "idle":
            self.state = message["state"]
        elif kind == "paper":
            self.paper = message["text"]
        elif kind == "error":
            raise TerminalFailure(f"program error: {message['message']}")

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


def _boot_limit(plan: Mapping[str, Any], platform: Mapping[str, Any]) -> float | None:
    values = (platform.get("timing", {}).get("boot_seconds"),
              plan.get("timing_budget", {}).get("max_boot_seconds"))
    return min((v for v in values if v is not None), default=None)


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


def _compare(showcase: Path, plan: Mapping[str, Any], actual: Mapping[str, bytes]) -> None:
    for artifact in plan["artifacts"]:
        kind = artifact["kind"]
        label = "tape" if kind == "paper_tape" else kind
        built = showcase / artifact["path"]
        expected = showcase / "expected" / built.name
        for path, name in ((expected, "expected evidence"), (built, "built artifact")):
            if not path.is_file():
                raise TerminalFailure(f"{label}: {name} {path.name} is missing")
            if path.read_bytes() != actual[kind]:
                raise TerminalFailure(f"{label}: the live run differs from the {name} {path.name}")


def run_terminal(pack_dir: Path, showcase: Path, plan: Mapping[str, Any],
                 platform: Mapping[str, Any]) -> dict[str, Any]:
    """Run the plan against the pack's program host and report one verdict for the whole run.

    Raises TerminalUnavailable when the pinned host is absent. Every other shortfall is a report with
    ``ok`` false, in which no probe passes.
    """
    script = plan.get("qa_script", [])
    node = node_executable(platform)
    cps = platform.get("timing", {}).get("chars_per_second")
    budget = plan.get("timing_budget", {})
    report: dict[str, Any] = {
        "ok": False, "error": None, "run_id": f"tty-{uuid.uuid4().hex}",
        "boot_seconds": None, "peak_cps": None, "sustained_cps": None, "samples": 0,
        "session_seconds": None, "transcript_sha256": None, "tape_sha256": None,
    }
    tagged = {step.get("probe") for step in script} & set(STEP_PROBES)
    report["probes"] = {probe: "fail" for probe in STEP_PROBES if probe in tagged}
    started = time.monotonic()
    try:
        errors = validate_steps(script)
        if errors or not cps:
            raise TerminalFailure("; ".join(errors) or "timing.chars_per_second is not set")
        with tempfile.TemporaryDirectory() as tmp:
            tape = Path(tmp) / "session.tape"
            run = _Run([str(node), str((pack_dir / "vm.mjs").resolve()), "serve",
                        str((showcase / "src").resolve()), str(tape)],
                       budget.get("max_session_seconds", DEFAULT_SESSION_S))
            try:
                report["boot_seconds"] = _drive(run, script, _boot_limit(plan, platform))
            finally:
                for session in run.sessions:
                    session.close()
                stamps = [session.stamps for session in run.sessions]
                report["samples"] = sum(map(len, stamps))
            actual = {"transcript": "".join(run.papers).encode("latin-1"),
                      "paper_tape": tape.read_bytes() if tape.is_file() else b""}
        report["transcript_sha256"] = hashlib.sha256(actual["transcript"]).hexdigest()
        report["tape_sha256"] = hashlib.sha256(actual["paper_tape"]).hexdigest()
        peak, errors = check_rate(stamps, cps)
        report["peak_cps"] = None if peak is None else round(peak, 3)
        if errors:
            raise TerminalFailure("; ".join(errors))
        report["sustained_cps"] = round(statistics.median(
            (WINDOW - 1) / (b - a) for s in stamps for a, b in zip(s, s[WINDOW - 1:])), 3)
        _compare(showcase, plan, actual)
        report["ok"] = True
        report["probes"] = dict.fromkeys(report["probes"], "pass")
    except TerminalFailure as exc:
        report["error"] = str(exc)
    report["session_seconds"] = round(time.monotonic() - started, 3)
    if report["boot_seconds"] is not None:
        report["boot_seconds"] = round(report["boot_seconds"], 3)
    return report
