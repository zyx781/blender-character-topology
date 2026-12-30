"""Audit explicitly declared orthographic paint UVs on evaluated Blender meshes.

Blender 4.5 background, read-only. Usage after Blender's -- separator:
--config ortho.json --out report.json [--max-error-texels .05] [--strict]

The source is the full, uncropped image. Coordinates in source and atlas are
continuous texel-edge coordinates, +x right and +y down. Only translation,
without atlas rotation, rescaling or mirroring, is supported per object.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np


def require(condition, message):
    if not condition:
        raise ValueError(message)


def distinct(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"Duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def pair(value, key, size=False):
    require(isinstance(value, list) and len(value) == 2 and all(map(number, value)),
            f"{key} requires two finite numbers")
    if size:
        require(all(type(x) is int and x > 0 for x in value), f"Invalid {key}")
    return value


def read_config(path, override):
    c = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct)
    required = {"projection", "camera", "uv_layer", "source_size", "atlas_size", "objects"}
    optional = {"pixel_aspect", "source_crop", "max_error_texels"}
    require(isinstance(c, dict), "Expected an object at the top level")
    require(required <= c.keys(), f"Missing fields {sorted(required - c.keys())}")
    require(c.keys() <= required | optional,
            f"Unknown fields {sorted(c.keys() - required - optional)}")
    require(c["projection"] == "ORTHO", "Only explicit ORTHO paint UVs are supported")
    for key in ("camera", "uv_layer"):
        require(isinstance(c[key], str) and c[key].strip(), f"Invalid {key}")
    pair(c["source_size"], "source_size", size=True)
    pair(c["atlas_size"], "atlas_size", size=True)
    threshold = c.get("max_error_texels", .05) if override is None else override
    require(number(threshold) and threshold >= 0, "Invalid maximum error in texels")
    c["max_error_texels"] = threshold
    items = c["objects"]
    require(isinstance(items, list) and items, "objects must be a nonempty list")
    seen = set()
    for item in items:
        require(isinstance(item, dict) and set(item) == {"name", "offset_texels"},
                "Each object needs just name and offset_texels")
        name = item["name"]
        require(isinstance(name, str) and name.strip() and name not in seen,
                f"Empty or duplicate object name {name!r}")
        seen.add(name)
        pair(item["offset_texels"], f"{name} offset_texels")
    return c


def camera_frame(c, scene, depsgraph):
    cam = bpy.context.view_layer.objects.get(c["camera"])
    require(cam is not None and cam.type == "CAMERA",
            f"Camera unavailable in active view layer: {c['camera']}")
    cam = cam.evaluated_get(depsgraph)
    require(cam.data.type == "ORTHO", f"{cam.name} is not an orthographic camera")
    r = scene.render
    w, h = c["source_size"]
    aspect = pair(c.get("pixel_aspect", [r.pixel_aspect_x, r.pixel_aspect_y]),
                  "pixel_aspect")
    require(min(aspect) > 0, "Pixel aspect must be positive")
    if "source_crop" in c:
        crop = c["source_crop"]
        origin = "config"
    elif r.use_border and r.use_crop_to_border:
        # Blender multiplies its normalized bottom-left borders in float32
        # before truncating. Float64 here shifts e.g. 800 * .90f by one pixel.
        def edge(size, value):
            return int(np.float32(size) * np.float32(value))

        x0, x1 = edge(w, r.border_min_x), edge(w, r.border_max_x)
        y0, y1 = edge(h, r.border_min_y), edge(h, r.border_max_y)
        crop = [x0, h - y1, x1 - x0, y1 - y0]
        origin = "scene_border"
    else:
        crop, origin = [0, 0, w, h], "full_frame"
    require(isinstance(crop, list) and len(crop) == 4
            and all(type(x) is int for x in crop),
            "source_crop needs [left, top, width, height] in integer source pixels")
    x, y, cw, ch = crop
    require(x >= 0 and y >= 0 and cw > 0 and ch > 0 and x + cw <= w and y + ch <= h,
            "source_crop is empty or outside source_size")
    # calc_matrix_camera uses Blender's actual sensor fit, aspect and shifted frame.
    P = np.array(cam.calc_matrix_camera(depsgraph, x=w, y=h,
                                       scale_x=aspect[0], scale_y=aspect[1]), float)
    V = np.array(cam.matrix_world.normalized().inverted(), float)
    require(np.all(np.isfinite(P)) and np.all(np.isfinite(V)), "Invalid camera transform")
    return dict(camera=cam.name, source_size=[w, h], pixel_aspect=aspect,
                source_crop=crop, crop_origin=origin,
                atlas_size=c["atlas_size"], uv_layer=c["uv_layer"],
                clip_range=[cam.data.clip_start, cam.data.clip_end],
                projection_matrix=P.tolist(), world_to_camera=V.tolist())


def statistics(errors, limit):
    med, p95 = np.percentile(errors, (50, 95))
    return dict(corners=int(len(errors)), median_texels=float(med), p95_texels=float(p95),
                max_texels=float(errors.max()), mean_texels=float(errors.mean()),
                rms_texels=float(np.sqrt(np.mean(errors * errors))),
                sum_texels=float(errors.sum()),
                over_limit=int(np.count_nonzero(errors > limit)))


def measure(item, frame, depsgraph, limit):
    o = bpy.context.view_layer.objects.get(item["name"])
    require(o is not None and o.type == "MESH", "Mesh unavailable in active view layer")
    ev = o.evaluated_get(depsgraph)
    me = ev.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        require(me is not None and len(me.loops), "Evaluated mesh contains no face corners")
        layer = me.uv_layers.get(frame["uv_layer"])
        require(layer is not None and len(layer.uv) == len(me.loops),
                f"Evaluated corner UV missing: {frame['uv_layer']}")
        p = np.empty((len(me.vertices), 3), np.float32)
        uv = np.empty((len(me.loops), 2), np.float32)
        index = np.empty(len(me.loops), np.int32)
        me.vertices.foreach_get("co", p.ravel())
        me.loops.foreach_get("vertex_index", index)
        layer.uv.foreach_get("vector", uv.ravel())
        require(np.isfinite(p).all() and np.isfinite(uv).all(), "Nonfinite geometry or UV")
        C = np.asarray(frame["world_to_camera"]) @ np.array(ev.matrix_world, float)
        clip = np.asarray(frame["projection_matrix"]) @ C
        ndc = p @ clip[:2, :3].T + clip[:2, 3]  # Orthographic projection has w=1.
        depth = -(p @ C[2, :3] + C[2, 3])
        xy = (ndc * [.5, -.5] + .5) * frame["source_size"]
        x0, y0, cw, ch = frame["source_crop"]
        local = xy[index] - [x0, y0]
        expected = local + item["offset_texels"]
        actual = (uv.astype(float) * [1., -1.] + [0., 1.]) * frame["atlas_size"]
        delta = actual - expected
        errors = np.hypot(delta[:, 0], delta[:, 1])
        require(np.all(np.isfinite(errors)), "Projection produced nonfinite distances")
        data = statistics(errors, limit)
        lo, hi = frame["clip_range"]
        i = int(errors.argmax())
        vertex = int(index[i])
        starts = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("loop_start", starts)
        poly_idx = int(starts.searchsorted(i, side="right") - 1)
        data.update(name=o.name, status="FAIL" if data["over_limit"] else "PASS",
                    vertices=len(p), polygons=len(me.polygons),
                    offset_texels=item["offset_texels"],
                    outside_crop=int(np.count_nonzero(
                        ((local < 0) | (local > [cw, ch])).any(axis=1))),
                    outside_clip=int(np.count_nonzero((depth[index] < lo) | (depth[index] > hi))),
                    outside_atlas=int(np.count_nonzero(
                        ((actual < 0) | (actual > frame["atlas_size"])).any(axis=1))),
                    worst=dict(loop=i, polygon=poly_idx, vertex=vertex,
                               corner_in_polygon=i - int(starts[poly_idx]),
                               expected_texels=expected[i].tolist(), actual_texels=actual[i].tolist(),
                               delta_texels=delta[i].tolist()))
        return data, errors
    finally:
        ev.to_mesh_clear()


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def audit(config, limit_override=None):
    scene = bpy.context.scene
    source = Path(bpy.data.filepath) if bpy.data.filepath else None
    sig = digest(source) if source and source.is_file() else None
    result = dict(status="ERROR", source=str(source) if source else None,
                  source_sha256=sig, blender=bpy.app.version_string, scene=scene.name,
                  view_layer=bpy.context.view_layer.name, frame=scene.frame_current,
                  subframe=scene.frame_subframe, config=str(config),
                  unit="atlas texels, Euclidean distance per evaluated polygon corner",
                  origin="top left, +x right, +y down, continuous edge coordinates",
                  scope="declared ORTHO paint meshes; no visibility or clipping filter",
                  objects={}, summary=None, failed_objects=[], errors=[])
    try:
        result["config_sha256"] = digest(config)
        c = read_config(config, limit_override)
        limit = result["max_error_texels"] = c["max_error_texels"]
        depsgraph = bpy.context.evaluated_depsgraph_get()
        result["projection"] = frame = camera_frame(c, scene, depsgraph)
        samples = []
        for item in c["objects"]:
            name = item["name"]
            try:
                record, errors = measure(item, frame, depsgraph, limit)
                samples.append(errors)
            except Exception as exc:
                record = dict(name=name, status="ERROR", error=str(exc))
                result["errors"].append(f"{name}: {exc}")
            result["objects"][name] = record
            if record["status"] != "PASS":
                result["failed_objects"].append(name)
        if samples:
            result["summary"] = statistics(np.concatenate(samples), limit)
            result["summary"].update(measured_objects=len(samples),
                                     declared_objects=len(c["objects"]))
    except Exception as exc:
        result["errors"].append(f"{type(exc).__name__}: {exc}")
    if sig:
        result["source_unchanged"] = source.is_file() and digest(source) == sig
        if not result["source_unchanged"]:
            result["errors"].append("Source file changed during audit")
    if not result["errors"]:
        result["status"] = "FAIL" if result["failed_objects"] else "PASS"
    return result


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--strict", action="store_true",
                        help="Exit 1 on any corner above threshold. Invalid data always exit 2.")
    parser.add_argument("--max-error-texels", type=float, help="Override the JSON limit")
    args = parser.parse_args(argv)
    result = audit(args.config, args.max_error_texels)
    code = 2 if result["errors"] else int(args.strict and result["status"] == "FAIL")
    result.update(strict=args.strict, exit_code=code)
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as fp:
            json.dump(result, fp, indent=2, ensure_ascii=False, allow_nan=False)
            fp.write("\n")
    except (OSError, ValueError) as exc:
        print(f"ERROR writing report: {exc}", file=sys.stderr, flush=True)
        return 2
    s = result["summary"] or {}
    print("EVALUATED_UV", result["status"], "corners", s.get("corners"),
          "max", s.get("max_texels"), "over", s.get("over_limit"),
          "report", args.out, flush=True)
    return code


if __name__ == "__main__":
    code = main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if code:
        raise SystemExit(code)

