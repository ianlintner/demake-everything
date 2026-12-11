#!/usr/bin/env python3
"""Remove one `static const uint8_t NAME[...] = { ... };` initializer from a C file.

The array is located purely by its name.  The removed lines are never printed,
logged or stored: only the line range and a count are reported.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path


def strip_symbol(text: str, name: str) -> tuple[str, int, int]:
    """Return (new_text, first_line, last_line) with the named array removed."""
    lines = text.splitlines(keepends=True)
    start_re = re.compile(
        r"^\s*static\s+const\s+uint8_t\s+" + re.escape(name) + r"\s*\[[^\]]*\]\s*=\s*\{"
    )
    starts = [i for i, ln in enumerate(lines) if start_re.match(ln)]
    if len(starts) != 1:
        raise ValueError(f"expected exactly one definition of {name}, found {len(starts)}")
    first = starts[0]
    for last in range(first, len(lines)):
        if re.match(r"^\s*\};", lines[last]) or (last == first and "};" in lines[last]):
            del lines[first : last + 1]
            return "".join(lines), first + 1, last + 1
    raise ValueError(f"unterminated definition of {name}")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: strip_symbol.py FILE SYMBOL", file=sys.stderr)
        return 2
    path, name = Path(argv[1]), argv[2]
    new_text, first, last = strip_symbol(path.read_text(encoding="utf-8"), name)
    if re.search(r"^\s*static\s+const\s+uint8_t\s+" + re.escape(name) + r"\b", new_text, re.M):
        raise ValueError(f"{name} definition still present")
    path.write_text(new_text, encoding="utf-8")
    print(f"removed {name}: {last - first + 1} lines ({first}-{last}) from {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
