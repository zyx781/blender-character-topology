"""Generate a tiny, disposable scene. The projection oracle uses view_frame via
world_to_camera_view; the checker instead uses calc_matrix_camera.
"""
import json
from pathlib import Path
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view


def create(work):
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError("Run from a blank background Blender process")
    scene = bpy.context.scene
    r = scene.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = 1600, 1000, 50
    r.pixel_aspect_x, r.pixel_aspect_y = 1.1, 1.8
    r.use_border = r.use_crop_to_border = True
    r.border_min_x, r.border_max_x = .15, .90
    r.border_min_y, r.border_max_y = .20, .70
    w, h = 800, 500
    aw, ah = 1536, 1024
    scene.frame_set(13)
    create_object = bpy.data.objects.new

    def add(obj):
        scene.collection.objects.link(obj)
        return obj

    def make_camera(name, shift, kind="ORTHO"):
        obj = add(create_object(name, bpy.data.cameras.new(name)))
        obj.data.type = kind
        obj.data.ortho_scale = 5.1
        obj.data.shift_x, obj.data.shift_y = shift, -.037
        obj.location = (2., -4., 3.)
        obj.rotation_euler = (-obj.location).to_track_quat("-Z", "Y").to_euler()
        obj.scale = (.83, .85, 1.01)
        return obj

    correct = make_camera("Paint Ortho", .041)
    scene.camera = make_camera("Other Ortho", .18)
    make_camera("Wrong Perspective", .041, "PERSP")
    follower = add(create_object("Constraint", None))
    follower.location = (.125, .1, .15)
    offsets = {}

    def face(name, dx, dy, *, quad=False, thick=False, bad=False, off=False,
             weights=False):
        ob = add(create_object(name, bpy.data.meshes.new(name)))
        me = ob.data
        faces = [(0, 1, 2, 3)] if quad else [(0, 1, 2), (0, 2, 3)]
        me.from_pydata([(-.48, -.34, .09), (.45, -.33, .03),
                        (.43, .35, -.09), (-.47, .35, .02)], [], faces)
        me.update()
        ob.rotation_euler = (.29, -.21, .52)
        ob.scale = (1.33, .83, 1.07)
        if off:
            ob.location = (20., -33., 22.)
        elif weights:
            ob.constraints.new("COPY_LOCATION").target = follower
            ob.shape_key_add(name="Basis")
            key = ob.shape_key_add(name="Lift")
            key.data[2].co.z += .13
            key.value = .75
        else:
            ob.location = (-.28, .18, .23)
        me.uv_layers.new(name="Paint")
        me.uv_layers.new(name="Unused")
        me.uv_layers.active_index = 1
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        current = ob.evaluated_get(deps)
        camera = correct.evaluated_get(deps)
        uv = []
        for i, loop in enumerate(current.data.loops):
            point = current.matrix_world @ current.data.vertices[loop.vertex_index].co
            q = world_to_camera_view(scene, camera, point)
            x = q.x * w - 120 + dx
            y = (1. - q.y) * h - 150 + dy
            if bad and i == 3:  # vertex 0 also belongs to the untouched first triangle.
                x, y = x + 3, y + 4
            uv.append((x / aw, 1. - y / ah))
        for data, value in zip(me.uv_layers["Paint"].uv, uv):
            data.vector = value
        if thick:
            mod = ob.modifiers.new(name="Generated sidewalls", type="SOLIDIFY")
            mod.thickness = .05
            mod.offset = -.25
        offsets[name] = dict(name=name, offset_texels=[dx, dy])
        return ob

    face("Face A", -18.25, 119.75, weights=True)
    face("Face B", 660, 415, quad=True)
    face("Raised", 304, 130, quad=True, thick=True)
    face("Bad Corner", 75, 65, bad=True)
    face("Off Frame", 2048, -1250, off=True)
    meta = dict(projection="ORTHO", camera=correct.name, uv_layer="Paint",
                source_size=[w, h], atlas_size=[aw, ah],
                max_error_texels=.05, objects=list(offsets.values()))
    (work / "fixture.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    path = work / "fixture.blend"
    if path.exists():
        raise FileExistsError(path)
    bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True, check_existing=True)


if __name__ == "__main__":
    create(Path(sys.argv[-1]).resolve())

