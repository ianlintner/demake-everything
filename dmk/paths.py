"""Path confinement for files a pack or showcase names."""
from __future__ import annotations

from pathlib import Path


def confined(path: Path, root: Path) -> Path:
    """``path`` with every link resolved, or ValueError when that lands outside ``root``."""
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"{path.name} resolves outside {root.name}/")
    return resolved
