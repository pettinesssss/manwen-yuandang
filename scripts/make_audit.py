"""生成第 1 天验收用的检查页面 01_data_prep/audit_samples/index.html（双击就能在浏览器里看）。

四块：切页抽查（原图 + 切好的左右页）、页码核对（原图底部印的页码 vs 台账算的页码）、
空白页一览、两册分界处。用法：uv run python scripts/make_audit.py
"""
import csv
import html
from pathlib import Path

import cv2
import numpy as np
import pymupdf as fitz

ROOT = Path(__file__).resolve().parents[1]
PREP = ROOT / "01_data_prep"
OUT = PREP / "audit_samples"
IMG = OUT / "img"
RAW = ROOT / "00_raw_sources"


def save_jpg(img, name, width):
    h, w = img.shape[:2]
    img = cv2.resize(img, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(IMG / name), img, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return f"img/{name}"


def spread(doc, p):
    pg = doc[p - 1]
    raw = doc.extract_image(pg.get_images()[0][0])["image"]
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def main():
    IMG.mkdir(parents=True, exist_ok=True)
    man = list(csv.DictReader(open(PREP / "manifest.csv", encoding="utf-8-sig")))
    by_pdf = {}
    for r in man:
        if r["pdf_page"]:
            by_pdf.setdefault((int(r["vol"]), int(r["pdf_page"])), {})[r["side"]] = r
    docs = {}

    def doc(vol):
        if vol not in docs:
            docs[vol] = fitz.open(RAW / f"旧满洲档（第{vol:02d}册）.pdf")
        return docs[vol]

    def clean(r, width):
        g = cv2.imread(str(PREP / r["file"]), cv2.IMREAD_GRAYSCALE)
        return save_jpg(g, Path(r["file"]).stem + f"_{width}.jpg", width)

    keys = sorted(by_pdf)
    step = max(1, len(keys) // 24)
    samples = keys[::step][:24]
    parts = ["<!doctype html><meta charset='utf-8'><title>第一天验收</title>",
             "<style>body{font-family:sans-serif;margin:16px;background:#fafafa}h2{margin-top:40px}"
             ".row{display:flex;gap:8px;align-items:flex-start;margin:12px 0;flex-wrap:wrap}"
             ".row img{border:1px solid #ccc;background:#fff}.cap{font-size:14px;color:#333;margin:4px 0}"
             ".grid{display:flex;flex-wrap:wrap;gap:6px}.grid div{font-size:12px;text-align:center}</style>",
             "<h1>第一天验收：切页、校色、台账</h1>",
             "<p>范围：1969 版第 1 册（《荒字档》第 1–298 页，《昃字档》第 299–571 页）。每块下面写了看什么。</p>"]

    parts.append("<h2>一、切页抽查（24 张，均匀抽）</h2><p>看：右边裁好的图是不是只剩正文加一圈窄边，"
                 "手指、页码、书口、邻页都裁掉了；有没有裁掉字；是不是白底黑字。空白页不裁，整页留着。</p>")
    for vol, p in samples:
        sides = by_pdf[(vol, p)]
        pages = " / ".join(f"{s}页=书上第 {sides[s]['page_1969']} 页（{sides[s]['ce'] or '—'}，"
                           f"{'空白' if sides[s]['blank'] == '1' else '有字'}）" for s in ("L", "R") if s in sides)
        orig = save_jpg(spread(doc(vol), p), f"orig_v{vol:02d}_p{p:04d}.jpg", 760)
        imgs = "".join(f"<img src='{clean(sides[s], 330)}' width=330>" for s in ("L", "R") if s in sides)
        parts.append(f"<div class='cap'>第 {vol} 册 PDF 第 {p} 页：{html.escape(pages)}</div>"
                     f"<div class='row'><img src='{orig}' width=760>{imgs}</div>")

    parts.append("<h2>二、页码核对</h2><p>看：每条图里书页底部印的页码，和左边写的台账页码是不是一样"
                 "（手指挡住的条目跳过）。</p>")
    for vol, p in samples:
        sides = by_pdf[(vol, p)]
        img = spread(doc(vol), p)
        h = img.shape[0]
        strip = save_jpg(img[int(h * 0.84): int(h * 0.98)], f"num_v{vol:02d}_p{p:04d}.jpg", 1100)
        txt = "　".join(f"{'左' if s == 'L' else '右'} {sides[s]['page_1969']}" for s in ("L", "R") if s in sides)
        parts.append(f"<div class='row'><div class='cap' style='width:150px'>台账：{txt}</div><img src='{strip}' width=1100></div>")

    risky = sorted((r for r in man if r["file"] and r["blank"] == "0"), key=lambda r: -float(r["ink_cut"]))[:16]
    parts.append("<h2>二之二、最可能裁到字的 16 页</h2><p>脚本按「裁掉的部分里还有多少墨迹」排出来的前 16 页，"
                 "左边原照片、右边裁好的图。看：右边有没有少了左边的字（书口、手指、页码被裁掉是对的）。</p>")
    for r in risky:
        img = spread(doc(int(r["vol"])), int(r["pdf_page"]))
        orig = save_jpg(img, f"orig_v{int(r['vol']):02d}_p{int(r['pdf_page']):04d}.jpg", 760)
        parts.append(f"<div class='cap'>书上第 {r['page_1969']} 页（{r['ce']}，{'左' if r['side'] == 'L' else '右'}页），"
                     f"裁掉部分的墨迹 = 框内的 {float(r['ink_cut']) * 100:.1f}%</div>"
                     f"<div class='row'><img src='{orig}' width=760><img src='{clean(r, 360)}' width=360></div>")

    blanks = [r for r in man if r["blank"] == "1"]
    parts.append(f"<h2>三、判成空白的页（共 {len(blanks)} 页）</h2><p>看：这些页是不是真的没有字。"
                 "有字却被判成空白的，记下页码告诉我。</p><div class='grid'>")
    for r in blanks:
        parts.append(f"<div><img src='{clean(r, 140)}' width=140><br>第 {r['page_1969']} 页 {r['ce']}</div>")
    parts.append("</div>")

    parts.append("<h2>四、两册分界和缺页</h2><p>看：第 297 页以前是《荒字档》（后半只有单数页有字），"
                 "第 299 页起两面都有字。第 258、259 页这套 PDF 里没有，下面也就没有。</p><div class='grid'>")
    want = {1, 2, 3, 256, 257, 260, 261, 295, 296, 297, 298, 299, 300, 301, 302, 569, 570, 571}
    for r in man:
        if r["file"] and int(r["page_1969"]) in want:
            parts.append(f"<div><img src='{clean(r, 200)}' width=200><br>第 {r['page_1969']} 页 {r['ce']}</div>")
    parts.append("</div>")
    (OUT / "index.html").write_text("\n".join(parts), encoding="utf-8")
    print("wrote", OUT / "index.html")


if __name__ == "__main__":
    main()
