"""Blender helper for reusing sculpt_portrait parts in an unrigged working copy."""
from pathlib import Path
import bpy


def copy_static_face(source, targets):
    """Replace only mesh data on explicit static targets. Keep scene transforms.

    The caller selects all face parts from the same character and local frame.
    Work on a separate copy. This function neither saves nor opens the main file.
    """
    source = Path(source).resolve(strict=True)
    if bpy.data.filepath and source == Path(bpy.data.filepath).resolve():
        raise ValueError("Choose the separate face master as source")
    targets = list(targets)
    keys = [o.name for o in targets]
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("Expected unique, named targets")
    def check(o):
        if (o.type != 'MESH' or o.mode != 'OBJECT' or o.library or o.data.library
                or o.data.shape_keys or o.vertex_groups or o.find_armature()
                or o.data.animation_data or o.animation_data
                or any(m.type not in {'SUBSURF', 'WEIGHTED_NORMAL'} for m in o.modifiers)
                or any(slot.link == 'OBJECT' for slot in o.material_slots)):
            raise ValueError("Static mesh with data-linked materials required: " + o.name)
    for o in targets:
        check(o)
    with bpy.data.libraries.load(str(source), link=False) as (src, dst):
        missing = set(keys).difference(src.objects)
        if missing:
            raise ValueError("Missing exact source names: " + repr(sorted(missing)))
        # Blender may rename 'Brow.001' to 'Brow.007'. Its request index is stable.
        dst.objects = keys.copy()
    parts = list(dst.objects)
    previous = [o.data for o in targets]
    try:
        if len(parts) != len(keys) or None in parts or len(set(parts)) != len(parts):
            raise RuntimeError("Incomplete or ambiguous import")
        for target, part in zip(targets, parts):
            check(part)
            if target.get("source_sha256") and part.get("source_sha256") != target["source_sha256"]:
                raise ValueError("Different reference sheet: " + target.name)
        for target, part in zip(targets, parts):
            target.data = part.data
        bpy.context.view_layer.update()
    except Exception:
        for target, data in zip(targets, previous):
            if target.data != data:
                target.data = data
        raise
    finally:
        for part in set(parts) - {None}:
            bpy.data.objects.remove(part, do_unlink=True)
    return keys
