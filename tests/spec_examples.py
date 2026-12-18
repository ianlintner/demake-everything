"""Read a numbered worked example from docs/SPEC-V2.md as parsed documents.

Later TTY-CORE tickets import :func:`example_documents` to read the 8.3
platform limits, so keep the name and the return shape (a list of dicts,
in document order) stable.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

SPEC = Path(__file__).resolve().parent.parent / "docs" / "SPEC-V2.md"
FENCE = re.compile(r"^```([A-Za-z0-9_-]*)[^\n]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
SECTION = re.compile(r"^(#{2,3})\s+(\d+(?:\.\d+)*)\.?\s", re.MULTILINE)


def fenced_blocks(text: str) -> list[tuple[str, int, str]]:
    """Return (language, starting line, body) for every fenced block."""
    return [(m.group(1).lower(), text.count("\n", 0, m.start()) + 1, m.group(2))
            for m in FENCE.finditer(text)]


def section_text(number: str, text: str | None = None) -> str:
    """Body of a numbered section (``"8.3"``), including its subsections."""
    text = SPEC.read_text(encoding="utf-8") if text is None else text
    match = next((m for m in SECTION.finditer(text) if m.group(2).rstrip(".") == number.rstrip(".")), None)
    if match is None:
        raise KeyError(f"no section {number!r} in {SPEC.name}")
    level = len(match.group(1))
    rest = text[match.end():]
    end = next((m.start() for m in SECTION.finditer(rest)
                if len(m.group(1)) <= level), len(rest))
    return rest[:end]


def example_documents(number: str, text: str | None = None) -> list[dict]:
    """Parsed YAML documents of the fenced blocks in section ``number``."""
    docs: list[dict] = []
    for language, _, body in (
        (m.group(1).lower(), 0, m.group(2))
        for m in FENCE.finditer(section_text(number, text))
    ):
        if language not in ("yaml", "yml"):
            continue
        parsed = yaml.safe_load_all(body)
        docs.extend(doc for doc in parsed if isinstance(doc, dict))
    return docs


def example_83(text: str | None = None) -> tuple[dict, dict]:
    """The `tty-asr33` platform and the `agent-chat-tty` plan of section 8.3."""
    docs = example_documents("8.3", text)
    if len(docs) < 2:
        raise ValueError(f"expected two documents in 8.3, got {len(docs)}")
    return docs[0], docs[1]
