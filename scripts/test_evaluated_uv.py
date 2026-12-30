"""CPU-only integration tests. Run with ordinary Python, not inside Blender.

python scripts/test_evaluated_uv.py --blender path/to/blender --work fresh_directory
"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "scripts/audit_evaluated_uv.py"
BUILD = ROOT / "scripts/fixture_evaluated_uv.py"


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def run(blender, work, case, args, expect):
    command = [blender, "--background", "--factory-startup", "--disable-autoexec",
               "--threads", "2", *map(str, args)]
    log = work / (case + ".log")
    with log.open("xb") as file:
        result = subprocess.run(command, cwd=work, stdout=file, stderr=subprocess.STDOUT,
                                timeout=180, check=False)
    if result.returncode != expect:
        detail = log.read_text(encoding="utf-8", errors="replace")[-900:]
        raise AssertionError(f"{case}: got {result.returncode}, expected {expect}\n{detail}")


def run_suite(blender, work):
    work.mkdir(parents=True, exist_ok=False)
    run(blender, work, "build", ["--python-exit-code", 2, "--python", BUILD, "--", work], 0)
    blend = work / "fixture.blend"
    checksum = digest(blend)
    all_args = json.loads((work / "fixture.json").read_text(encoding="utf-8"))
    records = {k["name"]: k for k in all_args.pop("objects")}
    results = {}

    def data(*names, **fields):
        return dict({**all_args, **fields}, objects=[deepcopy(records[n]) for n in names])

    def command(config, out, strict=True, more=()):
        return [blend, "--python-exit-code", 2, "--python", AUDIT, "--",
                "--config", config, "--out", out, *(["--strict"] if strict else []), *more]

    def case(name, config, expect, status, strict=True, more=()):
        src = work / (name + ".config.json")
        out = work / (name + ".report.json")
        src.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        run(blender, work, name, command(src, out, strict, more), expect)
        r = json.loads(out.read_text(encoding="utf-8"))
        check((r["status"], r["exit_code"]) == (status, expect), name)
        check(r["source_sha256"] == checksum and r["source_unchanged"], name)
        check(r["config_sha256"] == digest(src), name)
        results[name] = dict(status=r["status"], code=expect, summary=r["summary"])
        return r

    r = case("normal", data("Face A", "Face B"), 0, "PASS")
    check(r["summary"]["corners"] == 10 and r["summary"]["max_texels"] < .001,
          "Camera shift, aspect, constraints or shape interpolation")
    check(r["projection"]["source_crop"] == [120, 150, 600, 250], "Border crop")
    check(r["projection"]["crop_origin"] == "scene_border", "Scene border")
    cfg = data("Face A", "Face B", pixel_aspect=[1.1, 1.8], source_crop=[13, 27, 680, 440])
    for obj in cfg["objects"]:
        obj["offset_texels"][0] += 13 - 120
        obj["offset_texels"][1] += 27 - 150
    r = case("manual_crop", cfg, 0, "PASS")
    check(r["summary"]["max_texels"] < .001 and
          r["projection"]["crop_origin"] == "config", "Offset from cropped origin")

    r = case("thickness", data("Raised"), 1, "FAIL")
    check(r["summary"]["corners"] == r["summary"]["over_limit"] == 24
          and r["summary"]["max_texels"] > 1., "Evaluated Solidify shell and sidewalls")
    r = case("single_corner", data("Face B", "Bad Corner"), 1, "FAIL")
    s = r["summary"]
    w = r["objects"]["Bad Corner"]["worst"]
    check(s["corners"] == 10 and s["over_limit"] == 1 and w["loop"] == 3 and
          w["polygon"] == 1 and w["vertex"] == 0 and w["corner_in_polygon"] == 0,
          "UV seam on a shared vertex must be measured per loop")
    check(abs(s["sum_texels"] - 5.) < .002 and abs(s["max_texels"] - 5.) < .002 and
          abs(s["p95_texels"] - 2.75) < .002 and s["median_texels"] < .001,
          "Euclidean sum and statistics must aggregate all corners")
    check(r["failed_objects"] == ["Bad Corner"], "Object aggregation")
    case("report_only", data("Bad Corner"), 0, "FAIL", strict=False)
    case("override", data("Bad Corner", max_error_texels=.01), 0, "PASS",
         more=("--max-error-texels", "5.01"))
    case("wrong_camera", data("Face A", camera="Other Ortho"), 1, "FAIL")
    case("wrong_aspect", data("Face B", pixel_aspect=[1, 1]), 1, "FAIL")
    case("wrong_layer", data("Face B", uv_layer="Unused"), 1, "FAIL")
    r = case("off_frame", data("Off Frame"), 0, "PASS")["objects"]["Off Frame"]
    check(r["outside_crop"] == r["outside_clip"] == r["outside_atlas"] == 6,
          "Clipped corners must remain counted")
    case("missing_layer", data("Face A", uv_layer="Missing"), 2, "ERROR")
    case("perspective", data("Face B", camera="Wrong Perspective"), 2, "ERROR")
    case("unwrapped", data("Face A", projection="UNWRAP"), 2, "ERROR")
    case("duplicate", data("Face A", "Face A"), 2, "ERROR")
    case("negative_limit", data("Face A", max_error_texels=-1), 2, "ERROR")
    case("bad_crop", data("Face A", source_crop=[1, 2, 765, 600]), 2, "ERROR")
    config = data("Face B")
    config["objects"].append(dict(name="Absent", offset_texels=[0, 0]))
    r = case("missing_mesh", config, 2, "ERROR", strict=False)
    check(r["objects"]["Face B"]["status"] == "PASS" and
          r["objects"]["Absent"]["status"] == "ERROR", "Missing mesh must fail closed")
    out = work / "normal.report.json"
    saved = digest(out)
    run(blender, work, "no_clobber", command(work / "normal.config.json", out), 2)
    check(digest(out) == saved and digest(blend) == checksum, "Read-only invariant")
    results["no_clobber"] = dict(code=2, preserved=True)
    (work / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"PASS {len(results)} UV integration tests, output {work}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--work", type=Path, required=True)
    opt = parser.parse_args()
    exe = Path(opt.blender)
    run_suite(str(exe.resolve()) if exe.exists() else opt.blender, opt.work.resolve())

