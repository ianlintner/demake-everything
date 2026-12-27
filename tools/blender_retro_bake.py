"""Optional Blender helper for the deterministic mesh baker.

Import ``build_blender_command`` without bpy; the ``_run_bpy`` path is only
executed by Blender itself via ``blender --background --python <this file> --``.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path


def build_blender_command(blender_bin: str, in_path: Path, out_path: Path,
                          max_tris: int) -> list[str]:
    """Return the exact argv used to script a headless Blender bake."""
    if max_tris < 1:
        raise ValueError("max_tris must be positive")
    return [blender_bin, "--background", "--python-exit-code", "1",
            "--python", str(Path(__file__).resolve()),
            "--", "--in", str(in_path), "--out", str(out_path),
            "--max-tris", str(max_tris)]


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _run_bpy(in_path: Path, out_path: Path, max_tris: int) -> None:
    import bpy  # only available inside Blender

    if not in_path.is_file():
        raise FileNotFoundError(f"Blender input not found: {in_path}")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if in_path.suffix.lower() == ".glb":
        bpy.ops.import_scene.gltf(filepath=str(in_path))
    elif in_path.suffix.lower() == ".obj":
        bpy.ops.wm.obj_import(filepath=str(in_path))
    else:
        raise ValueError(f"unsupported Blender import: {in_path.suffix!r}")
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not meshes:
        raise ValueError("Blender import produced no meshes")
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    # Bake every imported node transform (Y-up->Z-up rotations on OBJ/GLB) into
    # mesh data: read_glb only accepts untransformed single-root nodes.
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    if in_path.suffix.lower() == ".obj":
        # OBJ MTL materials emit unsupported KHR_materials_specular in glTF;
        # fold diffuse tint into COLOR_0 and export a material-free mesh.
        diffuse = (obj.active_material.diffuse_color[:3]
                   if obj.active_material else (1., 1., 1.))
        tint = [int(round(_clamp(c, 0., 1.) * 255)) for c in diffuse]
        layer = obj.data.color_attributes.new(name="COLOR_0", type="FLOAT_COLOR", domain="CORNER")
        for datum in layer.data:
            datum.color = (*(c / 255 for c in tint), 1.)
        obj.data.materials.clear()
    tris = sum(max(1, len(poly.vertices) - 2) for poly in obj.data.polygons)
    if tris > max_tris:
        modifier = obj.modifiers.new("RetroDecimate", "DECIMATE")
        modifier.decimate_type = "COLLAPSE"
        modifier.ratio = max_tris / tris
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    triangulate = obj.modifiers.new("RetroTriangulate", "TRIANGULATE")
    bpy.ops.object.modifier_apply(modifier=triangulate.name)
    final_tris = len(obj.data.polygons)
    if final_tris > max_tris:
        raise ValueError(f"Blender output has {final_tris} triangles, limit {max_tris}")
    for polygon in obj.data.polygons:
        polygon.use_smooth = False
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.normals_make_consistent(inside=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.export_scene.gltf(filepath=str(out_path), export_format="GLB",
                              use_selection=False, export_yup=True,
                              export_original_specular=False)


def main(argv: Sequence[str] | None = None) -> None:
    args_list = list(sys.argv if argv is None else argv)
    # Blender passes its own flags before `--`; parse only our arguments after it.
    if "--" in args_list:
        args_list = args_list[args_list.index("--") + 1:]
    else:
        args_list = args_list[1:]
        # Without Blender's `--` delimiter, extra leading flags are ambiguous
        # and must fail loudly instead of being mistaken for adapter options.
        if any(token.startswith("-") for token in args_list
               if token not in ("--in", "--out", "--max-tris")):
            raise ValueError("pass adapter arguments after Blender's '--' delimiter")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--in", dest="in_path", type=Path, required=True)
    parser.add_argument("--out", dest="out_path", type=Path, required=True)
    parser.add_argument("--max-tris", type=int, required=True)
    args = parser.parse_args(args_list)
    _run_bpy(args.in_path.resolve(), args.out_path.resolve(), args.max_tris)


if __name__ == "__main__":
    main()
