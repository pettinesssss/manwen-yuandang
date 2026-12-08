"""全书切图验收页 01_data_prep/audit_samples/book.html（双击在浏览器里看，不联网）。

四块：页码抽查（PDF 原图底部印的页码 vs 台账算的页码，每册 4 页）；裁掉部分墨迹最多的 30 页、
框里压着手指最多的 30 页（看有没有裁到字、挡住字）；缺页和跳过的 PDF 张；按册翻的全书缩略图。
用法：python scripts/book_audit.py
"""
import csv
import html
import random
from pathlib import Path

import cv2
import numpy as np
import pymupdf as fitz

ROOT = Path(__file__).resolve().parents[1]
PREP = ROOT / "01_data_prep"
OUT = PREP / "audit_samples"
IMG = OUT / "book"


def jpg(img, name, width):
    h, w = img.shape[:2]
    cv2.imwrite(str(IMG / name), cv2.resize(img, (width, max(1, int(h * width / w))), interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 70])
    return f"book/{name}"


def raw_page(docs, r):
    v, p = int(r["vol"]), int(r["pdf_page"])
    if v not in docs:
        docs[v] = fitz.open(ROOT / "00_raw_sources" / f"旧满洲档（第{v:02d}册）.pdf")
    d = docs[v]
    im = cv2.imdecode(np.frombuffer(d.extract_image(d[p - 1].get_images()[0][0])["image"], np.uint8), cv2.IMREAD_GRAYSCALE)
    h, w = im.shape
    if r["side"] == "S":
        return im
    gx = int(r["gutter_x"])
    return im[:, :gx] if r["side"] == "L" else im[:, gx:]


def main():
    IMG.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open(PREP / "manifest.csv", encoding="utf-8-sig")))
    have = [r for r in rows if r["file"]]
    docs = {}
    H = ['<!doctype html><meta charset="utf-8"><title>全书切图验收</title><style>'
         'body{font-family:sans-serif;margin:16px}img{border:1px solid #ccc;margin:2px}'
         '.t{display:inline-block;text-align:center;font-size:11px;margin:2px}.b{opacity:.45}'
         'table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:3px 6px}</style>',
         "<h1>全书切图验收</h1>"]
    vols = sorted({int(r["vol"]) for r in have})
    H.append("<p>跳到：" + " ".join(f'<a href="#v{v}">第 {v} 册</a>' for v in vols) + "</p>")

    H.append("<h2>一、页码抽查</h2><p>左边是 PDF 原图下半截（页码印在这里），右边写着台账算出来的页码。两个数一样就对。</p>")
    rnd = random.Random(1)
    for v in vols:
        for r in rnd.sample([r for r in have if int(r["vol"]) == v and r["blank"] == "0"], 4):
            im = raw_page(docs, r)
            h = im.shape[0]
            H.append(f'<div class="t"><img src="{jpg(im[int(h * .6):], f"pn_{r["page_1969"]}.jpg", 360)}"><br>'
                     f'台账：第 {r["page_1969"]} 页（第 {v} 册 PDF {r["pdf_page"]}{r["side"]}）</div>')

    for title, key, note in (("二、裁掉部分墨迹最多的 30 页", "ink_cut", "左边原图、右边切好的图。看右边有没有少了字。"),
                             ("三、框里压着手指最多的 30 页", "finger_in_text", "看手指有没有挡住字；挡住的字识别时会标 [UNCLEAR]。")):
        H.append(f"<h2>{title}</h2><p>{note}</p>")
        for r in sorted(have, key=lambda r: -float(r[key] or 0))[:30]:
            clean = cv2.imread(str(PREP / r["file"]), cv2.IMREAD_GRAYSCALE)
            H.append(f'<div class="t"><img src="{jpg(raw_page(docs, r), f"{key}_{r["page_1969"]}_raw.jpg", 260)}">'
                     f'<img src="{jpg(clean, f"{key}_{r["page_1969"]}_cl.jpg", 260)}"><br>'
                     f'第 {r["page_1969"]} 页　{key}={r[key]}</div>')

    H.append("<h2>四、缺页和跳过的 PDF 张</h2><table><tr><th>页</th><th>册</th><th>说明</th></tr>")
    for r in rows:
        if r["note"]:
            H.append(f"<tr><td>{r['page_1969']}</td><td>{r['vol']}</td><td>{html.escape(r['note'])}</td></tr>")
    H.append("</table><table><tr><th>册</th><th>PDF 张</th><th>为什么跳过</th></tr>")
    for r in csv.DictReader(open(PREP / "pdf_skip.csv", encoding="utf-8")):
        H.append(f"<tr><td>{r['vol']}</td><td>{r['pdf_page']}</td><td>{html.escape(r['why'])}</td></tr>")
    H.append("</table>")

    H.append("<h2>五、全书缩略图</h2><p>按书上页码排，淡的是判成空白的页。看有没有切歪、裁到字、左右页切反。</p>")
    for v in vols:
        H.append(f'<h3 id="v{v}">第 {v} 册</h3>')
        for r in (r for r in rows if r["vol"] and int(r["vol"]) == v):
            if not r["file"]:
                H.append(f'<div class="t">第 {r["page_1969"]} 页<br>（没有图）</div>')
                continue
            im = cv2.imread(str(PREP / r["file"]), cv2.IMREAD_GRAYSCALE)
            cls = ' class="b"' if r["blank"] == "1" else ""
            H.append(f'<div class="t"><img{cls} src="{jpg(im, f"th_{r["page_1969"]}.jpg", 110)}"><br>{r["page_1969"]}</div>')
    (OUT / "book.html").write_text("\n".join(H), encoding="utf-8")
    print("wrote", OUT / "book.html")


if __name__ == "__main__":
    main()
