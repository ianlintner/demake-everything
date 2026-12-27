"""Path confinement for files a pack or showcase names."""
from __future__ import annotations

import os
from pathlib import Path


def confined(path: Path, root: Path) -> Path:
    """``path`` with every link resolved, or ValueError when that lands outside ``root``."""
    try:
        resolved, top = path.resolve(), root.resolve()
    except RuntimeError as exc:  # a link loop, before Python 3.13
        raise ValueError(f"{path.name}: {exc}") from None
    if not resolved.is_relative_to(top):
        raise ValueError(f"{path.name} resolves outside {root.name}/")
    return resolved


def _unreadable(exc: OSError) -> None:
    raise exc


def confined_tree(root: Path) -> None:
    """ValueError when ``root``, or any link below it, resolves outside.

    Call this on a pack or showcase before reading anything in it or running its build.
    """
    real = confined(root, root.parent)
    if not real.is_dir():
        return  # the caller reports what is missing
    for folder, dirs, files in os.walk(real, onerror=_unreadable):
        for name in (*dirs, *files):
            path = Path(folder, name)
            if path.is_symlink():
                confined(path, real)
