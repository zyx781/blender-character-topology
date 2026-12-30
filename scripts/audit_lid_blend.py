"""Sweep two independent facial shape keys in Blender background mode.

The first control closes the eyes. The second can be any expression that
still permits full closure. Only camera-ray visibility is assessed.
"""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import sys

import bpy


def run(args):
    if args.key == args.expression:
        raise ValueError("Choose different shape keys for closure and expression")
    levels = args.level or [0., .5, 1.]
    if not all(math.isfinite(x) and 0. <= x <= 1. for x in levels):
        raise ValueError("Expression levels must be in [0,1]")
    if len(set(levels)) != len(levels):
        raise ValueError("Duplicate expression weight")
    if not (8 <= args.grid <= 512 and 1 <= args.steps <= 100):
        raise ValueError("Use grid 8..512 and steps 1..100")
    if args.angle and not all(math.isfinite(x) for x in args.angle):
        raise ValueError("Nonfinite angle")
    src = Path(__file__).with_name("audit_eye_visibility.py")
    spec = importlib.util.spec_from_file_location("blender_lid_visibility", src)
    test = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(test)
    sc = bpy.context.scene
    control = sc.objects[args.control]
    block = control.data.shape_keys.key_blocks[args.expression]
    initial = block.value
    args.lid = [args.control]
    results, issues = [], []
    try:
        for value in levels:
            block.value = value
            bpy.context.view_layer.update()
            if abs(block.value - value) > 1e-5:
                raise ValueError("Unable to set expression, check drivers and limits")
            result = test.run(args)
            if abs(block.value - value) > 1e-5:
                raise ValueError("Expression changed during blink evaluation")
            issues.extend(f"{args.expression}={value:g}  {x}" for x in result["issues"])
            results.append(dict(weight=value, blink=result))
    finally:
        block.value = initial
        bpy.context.view_layer.update()
    return dict(expression=args.expression, control=args.control, tests=results,
                issues=issues, result="REVIEW" if issues else "PASS")


def main():
    if not bpy.app.background:
        raise RuntimeError("Run in background Blender")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--eye", action="append", required=True)
    ap.add_argument("--control", required=True)
    ap.add_argument("--key", default="Blink")
    ap.add_argument("--expression", required=True)
    ap.add_argument("--level", action="append", type=float)
    ap.add_argument("--angle", action="append", type=float)
    ap.add_argument("--steps", type=int, default=10)
    ap.add_argument("--grid", type=int, default=80)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if args.out.exists():
        raise FileExistsError(args.out)
    data = run(args)
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
    for row in data["tests"]:
        print(row["weight"], row["blink"]["result"],
              [(v["eye"], v["angle_deg"], v["visible"][-1]) for v in row["blink"]["views"]])
    print(data["issues"])
    if args.strict and data["issues"]:
        raise RuntimeError("Review eye visibility in the output report")


if __name__ == "__main__":
    main()

