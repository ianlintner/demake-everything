"""Scene registry and loader for `dmk art` (ART-FORGE ticket 3).

A scene spec is either ``builtin:<name>`` or a path to a Python file exposing
a callable ``build_scene``.  Custom scenes may return a VoxelGrid (rendered
with the default RenderConfig) or an explicit `(VoxelGrid, RenderConfig)` pair.

Trust: loading a custom scene executes that file as Python with the full
privileges of the invoking process.  Only load scene files you authored or
otherwise trust; builtin scenes never execute external code.
"""
from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path

from dmk.art.examples import build_dungeon_keep, build_martian_compound
from dmk.art.geom import VoxelGrid
from dmk.art.render import RenderConfig

SceneBuilder = Callable[[], tuple[VoxelGrid, RenderConfig]]

BUILTIN_SCENES: dict[str, SceneBuilder] = {
    "martian_compound": build_martian_compound,
    "dungeon_keep": build_dungeon_keep,
}


def load_scene(scene_spec: str) -> tuple[VoxelGrid, RenderConfig]:
    """Resolve a builtin name or a Python scene file into a renderable scene."""
    if scene_spec.startswith("builtin:"):
        name = scene_spec.split(":", 1)[1]
        builder = BUILTIN_SCENES.get(name)
        if builder is None:
            raise ValueError(f"Unknown builtin scene: {scene_spec!r}")
        return builder()

    path = Path(scene_spec).resolve()
    if not path.is_file() or path.suffix != ".py":
        raise FileNotFoundError(f"Scene file not found (expected .py): {path}")

    spec = importlib.util.spec_from_file_location(f"dmk_art_scene_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Cannot import scene file: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    builder = getattr(module, "build_scene", None)
    if not callable(builder):
        raise ValueError(f"Scene file has no callable build_scene: {path}")

    result = builder()
    if isinstance(result, VoxelGrid):
        return result, RenderConfig()
    if (isinstance(result, tuple) and len(result) == 2
            and isinstance(result[0], VoxelGrid)
            and isinstance(result[1], RenderConfig)):
        return result[0], result[1]
    raise ValueError(
        "build_scene must return a VoxelGrid or (VoxelGrid, RenderConfig)")
