"""Create an offline comparison of two orthographic views. Standard library only."""

import argparse
import base64
import html
import math
from pathlib import Path
from string import Template
import struct


DEFAULT_TITLE = "正面神态对照"


def _jpeg_size(data):
    # Skip whole segments (including embedded thumbnails) to the first SOF.
    pos = 2
    while pos < len(data) and data[pos] == 0xff:
        while pos < len(data) and data[pos] == 0xff:
            pos += 1
        if pos + 3 > len(data):
            break
        marker = data[pos]
        pos += 1
        if marker in (0xda, 0xd9):
            break
        if marker == 1 or 0xd0 <= marker <= 0xd7:
            continue
        length = int.from_bytes(data[pos:pos + 2], "big")
        if length < 2 or pos + length > len(data):
            break
        if 0xc0 <= marker <= 0xcf and marker not in (0xc4, 0xc8, 0xcc):
            if length < 8:
                break
            height, width = struct.unpack_from(">HH", data, pos + 3)
            return width, height
        pos += length
    raise ValueError("无法读取 JPEG 尺寸")


def _read_image(path):
    data = Path(path).read_bytes()
    if (data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
            and len(data) >= 45 and data.endswith(b"\0\0\0\0IEND\xaeB`\x82")):
        kind = "png"
        width, height = struct.unpack_from(">II", data, 16)
    elif data.startswith(b"\xff\xd8") and b"\xff\xd9" in data:
        kind = "jpeg"
        width, height = _jpeg_size(data)
    else:
        raise ValueError(f"请提供完整的 PNG 或 JPEG 文件：{path}")
    if not width or not height:
        raise ValueError(f"图像尺寸无效：{path}")
    return width, height, f"data:image/{kind};base64," + base64.b64encode(data).decode("ascii")


def _center(center, width, height, name):
    x, y = map(float, center)
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(f"{name}锚点必须位于图内，图像尺寸为 {width} × {height}")
    return x, y


def build_comparison(*, sheet, render, sheet_center, render_center,
                     sheet_span, render_span, out, title=DEFAULT_TITLE) -> Path:
    """Write a new HTML file. Use raw pixel (x, y) from each top-left corner.

    The spans measure the same physical distance in pixels, or pixels per
    common unit. The render defines the viewport. No rotation or warping.
    """
    out = Path(out)
    if out.exists():
        raise FileExistsError(f"输出已存在，拒绝覆盖：{out}")
    sheet_span, render_span = float(sheet_span), float(render_span)
    if not all(math.isfinite(n) and n > 0 for n in (sheet_span, render_span)):
        raise ValueError("两个尺度都必须是有限正数")
    sw, sh, sheet_src = _read_image(sheet)
    rw, rh, render_src = _read_image(render)
    sx, sy = _center(sheet_center, sw, sh, "原稿")
    rx, ry = _center(render_center, rw, rh, "渲染")
    scale = render_span / sheet_span
    # Map (x, y) to (rx, ry) + scale * ((x, y) - (sx, sy)).
    width = 100 * sw * scale / rw
    left = 100 * (rx - sx * scale) / rw
    top = 100 * (ry - sy * scale) / rh
    if not width or not all(map(math.isfinite, (width, left, top))):
        raise ValueError("尺度比超出可用范围")
    page = _PAGE.substitute(
        title=html.escape(title), sheet=sheet_src, render=render_src,
        aspect=f"{rw} / {rh}", origin=f"{100 * rx / rw}% {100 * ry / rh}%",
        width=width, left=left, top=top, scale=f"{scale:.6g}",
        source_point=f"{sx:g}, {sy:g}", target_point=f"{rx:g}, {ry:g}",
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as handle:
        handle.write(page)
    return out


_PAGE = Template("""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>$title</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#151e2b;color:#f7f3eb;font:15px/1.55 "Microsoft YaHei",sans-serif}
main{width:min(94vw,164vh,1300px);margin:3vh auto}
header,.tools,label,section{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header{justify-content:space-between;margin-bottom:12px}
h1{font-size:23px;font-weight:520;letter-spacing:.065em;margin:0;overflow-wrap:anywhere}
button{border-radius:8px;border:1px solid #566677;color:#dcecf2;padding:7px 15px;background:#253243;cursor:pointer;font:inherit}
button[aria-pressed=true]{background:#b6e2df;color:#142831;border-color:#b6e2df}
button:hover{border-color:white}
#pictures{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.frame{position:relative;overflow:hidden;border-radius:12px;background:white;aspect-ratio:$aspect}
.layer,#model{position:absolute;inset:0}
.layer{transform:scale(var(--zoom,1));transform-origin:$origin}
img{display:block;width:100%;height:auto;image-orientation:none}
#sheet{position:absolute;width:$width%;left:$left%;top:$top%}
#model{background:white}
.tag{position:absolute;top:12px;left:12px;background:#172434dc;color:white;border-radius:6px;font-size:13px;padding:4px 11px;pointer-events:none}
#pictures.merged{display:block;width:min(100%,72vh);margin:auto}
.merged .first,[hidden]{display:none}
section{justify-content:center;margin:14px 0}
input{accent-color:#94dadb;cursor:pointer}
#opacity{width:min(55vw,480px)}
output{font-variant-numeric:tabular-nums;min-width:3.6em}
footer{color:#b6c7d8;font-size:13px;margin-top:14px}
summary{cursor:pointer;color:#a8cfcf}
@media(max-width:670px){#pictures{grid-template-columns:1fr;gap:8px}.tools,label{gap:6px}button{padding:6px 9px}h1{font-size:19px}}
</style>
<main>
<header>
  <h1>$title</h1>
  <div class="tools">
    <button id="pair" aria-pressed="true">并排</button>
    <button id="mix" aria-pressed="false">叠加</button>
    <label>同步放大 <input id="zoom" type="range" min="100" max="300" value="100" step="5"></label>
    <output id="level" for="zoom">100%</output>
  </div>
</header>
<div id="pictures">
  <div class="frame first">
    <div id="original" class="layer"><img id="sheet" alt="三视图原稿" src="$sheet"></div>
    <div class="tag">三视图原稿</div>
  </div>
  <div class="frame">
    <div id="stack" class="layer"><div id="model"><img alt="Blender 正面渲染" src="$render"></div></div>
    <div class="tag" id="tag">Blender 正面</div>
  </div>
</div>
<section id="adjust" hidden>
  <span>原稿</span><input id="opacity" aria-label="渲染图不透明度" type="range" min="0" max="100" value="50"><span>渲染</span>
</section>
<footer>
  已用于配准的锚点和尺度不能作为独立验收依据。请检查未参与配准的部位。
  <details><summary>查看配准参数</summary>
    以左上角为像素原点，原稿锚点 ($source_point) 对齐渲染锚点 ($target_point)。原稿等比缩放至 $scale 倍，仅作平移和等比缩放。
  </details>
</footer>
</main>
<script>
const el = id => document.getElementById(id);
function compare(merged) {
  el(merged ? 'stack' : 'original').prepend(el('sheet'));
  el('pictures').classList.toggle('merged', merged);
  el('pair').setAttribute('aria-pressed', !merged);
  el('mix').setAttribute('aria-pressed', merged);
  el('adjust').hidden = !merged;
  updateOpacity();
}
function updateOpacity() {
  const merged = !el('adjust').hidden;
  const amount = el('opacity').value;
  el('model').style.opacity = merged ? amount / 100 : 1;
  el('tag').textContent = merged ? '渲染 ' + amount + '%' : 'Blender 正面';
}
function updateZoom() {
  el('pictures').style.setProperty('--zoom', el('zoom').value / 100);
  el('level').textContent = el('zoom').value + '%';
}
el('pair').onclick = () => compare(false);
el('mix').onclick = () => compare(true);
el('opacity').oninput = updateOpacity;
el('zoom').oninput = updateZoom;
updateZoom();
</script>
</html>
""")


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成可离线使用的正交正面对照页，坐标从图像左上角起算。")
    for name, label in (("sheet", "三视图原稿"), ("render", "正面渲染")):
        parser.add_argument(f"--{name}", required=True, type=Path, help=f"{label} PNG 或 JPEG")
        parser.add_argument(f"--{name}-center", required=True, type=float, nargs=2,
                            metavar=("X", "Y"), help=f"{label}锚点像素坐标")
        parser.add_argument(f"--{name}-span", required=True, type=float,
                            help=f"{label}中同一段距离的像素数，或每单位像素数")
    parser.add_argument("--out", required=True, type=Path, help="新的 HTML 文件路径")
    parser.add_argument("--title", default=DEFAULT_TITLE, help="页面标题")
    args = parser.parse_args(argv)
    try:
        print(build_comparison(**vars(args)))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
