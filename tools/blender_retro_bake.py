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
    # Only the Python host constructs argv. Blender itself needs no dmk installation.
    from dmk.mesh.bake import _build_blender_command
    return _build_blender_command(blender_bin, in_path, out_path, max_tris)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _obj_material(bpy, obj) -> None:
    # Our single-primitive reader accepts COLOR_0 and one base-color PNG, but
    # not glTF material extensions. Keep only a neutral material for the map.
    used = {p.material_index for p in obj.data.polygons}
    if len(used) != 1:
        raise ValueError("expected exactly one OBJ material assignment")
    index = used.pop()
    mat = obj.material_slots[index].material if obj.material_slots else None
    tint = mat.diffuse_color[:3] if mat else (1., 1., 1.)
    image = None
    if mat and mat.node_tree:
        shader = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not shader:
            raise ValueError("unsupported OBJ material shader")
        for link in shader.inputs["Base Color"].links:
            node = link.from_node
            if node.type != "TEX_IMAGE" or not node.image or not node.image.size[0]:
                raise ValueError("missing or unsupported OBJ base-color texture")
            if not obj.data.uv_layers or node.inputs["Vector"].is_linked:
                raise ValueError("textured OBJ requires untransformed UVs")
            image = node.image
    layer = obj.data.color_attributes.new(name="COLOR_0", type="FLOAT_COLOR", domain="CORNER")
    color = tuple(round(_clamp(c, 0., 1.) * 255) / 255 for c in tint) + (1.,)
    for datum in layer.data:
        datum.color = color
    obj.data.materials.clear()
    if image is not None:
        clean = bpy.data.materials.new("Base Color")
        if not clean.node_tree:
            clean.use_nodes = True
        tree = clean.node_tree
        bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image, tex.interpolation = image, "Closest"
        tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        obj.data.materials.append(clean)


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
    export_args = {}
    if in_path.suffix.lower() == ".obj":
        _obj_material(bpy, obj)
        export_args["export_vertex_color"] = "ACTIVE"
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
                              export_original_specular=False, **export_args)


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
