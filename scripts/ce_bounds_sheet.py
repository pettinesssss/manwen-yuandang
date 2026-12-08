"""生成合装各册原档分界核查用的缩略图拼页，以及分界验收页 index.html。

缩略图拼页：按书上页码排，每页 10x10 格（最多 100 页），图下标页码，空白页标 BLANK、缺页标 MISS。
验收页：若 01_data_prep/ce_bounds.csv 已存在，生成 01_data_prep/audit_samples/ce_bounds/index.html，
每个册内分界一行，放分界前两页和后两页的图及 evidence。

用法：PYTHONUTF8=1 .venv/Scripts/python.exe scripts/ce_bounds_sheet.py [--vols 3 4 ...] [--only-html]
"""
import argparse
import csv
import html
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PREP = ROOT / "01_data_prep"
OUT = PREP / "audit_samples" / "ce_bounds"

TARGET_VOLS = (3, 4, 5, 6, 7, 8, 10)
COLS, ROWS = 10, 10
PER_SHEET = COLS * ROWS
IMG_W, IMG_H = 120, 180
LBL_H = 22
PAD = 6
HDR_H = 34
CELL_W = IMG_W + PAD
CELL_H = IMG_H + LBL_H + PAD


def load_manifest():
    with open(PREP / "manifest.csv", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def fit_thumb(im, max_w, max_h):
    h, w = im.shape[:2]
    scale = min(max_w / w, max_h / h)
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    return cv2.resize(im, (nw, nh), interpolation=cv2.INTER_AREA)


def make_sheet(vol, chunk, sheet_idx):
    n_rows = (len(chunk) + COLS - 1) // COLS
    canvas_w = COLS * CELL_W + PAD
    canvas_h = HDR_H + n_rows * CELL_H + PAD
    canvas = np.full((canvas_h, canvas_w, 3), 245, dtype=np.uint8)

    p0, p1 = chunk[0]["page_1969"], chunk[-1]["page_1969"]
    cv2.putText(
        canvas,
        f"Vol {vol:02d}  Sheet {sheet_idx:02d}  p.{p0} - p.{p1}",
        (10, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (30, 30, 30),
        2,
        cv2.LINE_AA,
    )

    for i, r in enumerate(chunk):
        col = i % COLS
        row = i // COLS
        x0 = PAD + col * CELL_W
        y0 = HDR_H + row * CELL_H
        is_blank = r["blank"] == "1"
        missing = not r["file"]

        box_bg = (225, 225, 225) if missing else (255, 255, 255)
        canvas[y0 : y0 + IMG_H, x0 : x0 + IMG_W] = box_bg

        if not missing:
            im = cv2.imread(str(PREP / r["file"]), cv2.IMREAD_COLOR)
            if im is not None:
                th = fit_thumb(im, IMG_W - 2, IMG_H - 2)
                th_h, th_w = th.shape[:2]
                ox = x0 + (IMG_W - th_w) // 2
                oy = y0 + (IMG_H - th_h) // 2
                canvas[oy : oy + th_h, ox : ox + th_w] = th

        border = (90, 90, 220) if is_blank else ((140, 140, 140) if missing else (195, 195, 195))
        cv2.rectangle(canvas, (x0, y0), (x0 + IMG_W - 1, y0 + IMG_H - 1), border, 2 if is_blank else 1)

        ly = y0 + IMG_H
        lbl_bg = (210, 210, 255) if is_blank else ((215, 215, 215) if missing else (238, 238, 238))
        canvas[ly : ly + LBL_H, x0 : x0 + IMG_W] = lbl_bg
        tag = f"{r['page_1969']} BLANK" if is_blank else (f"{r['page_1969']} MISS" if missing else r["page_1969"])
        color = (20, 20, 180) if is_blank else (30, 30, 30)
        cv2.putText(canvas, tag, (x0 + 4, ly + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.43, color, 1, cv2.LINE_AA)

    name = f"v{vol:02d}_s{sheet_idx:02d}_{p0}-{p1}.jpg"
    cv2.imwrite(str(OUT / name), canvas, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return name


def build_sheets(rows, vols):
    OUT.mkdir(parents=True, exist_ok=True)
    written = []
    for v in vols:
        vr = [r for r in rows if r["vol"] and int(r["vol"]) == v]
        for idx, start in enumerate(range(0, len(vr), PER_SHEET), 1):
            written.append(make_sheet(v, vr[start : start + PER_SHEET], idx))
    print(f"wrote {len(written)} contact sheets in {OUT}")
    return written


def save_page_jpg(by_page, page_num, pages_dir, width=300):
    r = by_page.get(page_num)
    if not r or not r["file"]:
        return None, r
    im = cv2.imread(str(PREP / r["file"]), cv2.IMREAD_GRAYSCALE)
    if im is None:
        return None, r
    h, w = im.shape[:2]
    scale = min(width / w, 460 / h)
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    out_name = f"p{page_num}.jpg"
    cv2.imwrite(str(pages_dir / out_name), cv2.resize(im, (nw, nh), interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 80])
    return f"pages/{out_name}", r


def build_index_html(rows, bounds_path=PREP / "ce_bounds.csv"):
    if not bounds_path.exists():
        print(f"skip index.html: {bounds_path} not found")
        return
    with open(bounds_path, encoding="utf-8-sig") as f:
        bounds = list(csv.DictReader(f))

    by_page = {int(r["page_1969"]): r for r in rows}
    pages_dir = OUT / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    by_vol = {}
    for b in bounds:
        by_vol.setdefault(int(b["vol"]), []).append(b)

    H = [
        '<!doctype html><meta charset="utf-8"><title>合装各册原档分界核查</title><style>',
        'body{font-family:sans-serif;margin:16px;color:#222}',
        'table{border-collapse:collapse;margin-bottom:24px;width:100%}',
        'th,td{border:1px solid #ccc;padding:6px 8px;vertical-align:top;text-align:left}',
        'th{background:#f4f4f4}',
        '.row-unsure{background:#fff8e1}',
        '.badge-unsure{display:inline-block;background:#e65100;color:#fff;padding:1px 6px;border-radius:3px;font-size:12px}',
        '.badge-sure{display:inline-block;background:#2e7d32;color:#fff;padding:1px 6px;border-radius:3px;font-size:12px}',
        '.pages{display:flex;align-items:flex-end;gap:6px;flex-wrap:nowrap}',
        '.pg{text-align:center;font-size:12px;border:1px solid #ddd;padding:3px;background:#fafafa}',
        '.pg img{display:block;max-height:360px;max-width:240px;margin:0 auto}',
        '.pg.blank{border-color:#e57373;background:#ffebee}',
        '.divider{width:3px;min-height:360px;background:#d32f2f;margin:0 4px;align-self:stretch}',
        '.ev{max-width:340px;font-size:13px;line-height:1.5}',
        '</style>',
        '<h1>合装各册原档分界核查</h1>',
        '<p>跳到：' + ' '.join(f'<a href="#v{v}">第 {v} 册</a>' for v in sorted(by_vol)) + '</p>',
    ]

    H.append('<h2>总览</h2><table><tr><th>1969 册</th><th>原档</th><th>起页</th><th>止页</th><th>页数</th><th>把握</th><th>依据</th></tr>')
    for v in sorted(by_vol):
        for b in by_vol[v]:
            pf, pt = int(b["page_from"]), int(b["page_to"])
            cls = ' class="row-unsure"' if b["sure"] != "是" else ""
            badge = '<span class="badge-sure">是</span>' if b["sure"] == "是" else f'<span class="badge-unsure">{html.escape(b["sure"])}</span>'
            H.append(
                f'<tr{cls}><td>第 {v} 册</td><td>{html.escape(b["ce"])}</td><td>{pf}</td><td>{pt}</td>'
                f'<td>{pt - pf + 1}</td><td>{badge}</td><td class="ev">{html.escape(b["evidence"])}</td></tr>'
            )
    H.append('</table>')

    H.append('<h2>各分界前后两页对比</h2>')
    for v in sorted(by_vol):
        items = by_vol[v]
        H.append(f'<h3 id="v{v}">第 {v} 册（{" / ".join(html.escape(x["ce"]) for x in items)}）</h3>')
        H.append('<table><tr><th>分界</th><th>前两页 ｜ 后两页（红线为分界）</th><th>依据</th></tr>')
        for prev_b, cur_b in zip(items, items[1:]):
            p = int(cur_b["page_from"])
            cls = ' class="row-unsure"' if cur_b["sure"] != "是" else ""
            badge = '<span class="badge-sure">是</span>' if cur_b["sure"] == "是" else f'<span class="badge-unsure">{html.escape(cur_b["sure"])}</span>'

            cells = []
            for offset, num in enumerate((p - 2, p - 1, p, p + 1)):
                if offset == 2:
                    cells.append('<div class="divider"></div>')
                src, r = save_page_jpg(by_page, num, pages_dir)
                is_blank = bool(r and r["blank"] == "1")
                pcls = "pg blank" if is_blank else "pg"
                tag = "（空白）" if is_blank else ("（缺页）" if not src else "")
                img_html = f'<img src="{src}">' if src else '<div style="width:140px;height:200px;line-height:200px;color:#888">无图</div>'
                cells.append(f'<div class="{pcls}">{img_html}<div>第 {num} 页{tag}</div></div>')

            H.append(
                f'<tr{cls}><td><b>{html.escape(prev_b["ce"])} → {html.escape(cur_b["ce"])}</b><br>'
                f'止于 {prev_b["page_to"]} / 起于 {cur_b["page_from"]}<br>{badge}</td>'
                f'<td><div class="pages">{"".join(cells)}</div></td>'
                f'<td class="ev">{html.escape(cur_b["evidence"])}</td></tr>'
            )
        H.append('</table>')

    out_html = OUT / "index.html"
    out_html.write_text("\n".join(H), encoding="utf-8")
    print("wrote", out_html)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vols", type=int, nargs="+", default=list(TARGET_VOLS))
    ap.add_argument("--only-html", action="store_true")
    args = ap.parse_args()

    rows = load_manifest()
    if not args.only_html:
        build_sheets(rows, args.vols)
    build_index_html(rows)


if __name__ == "__main__":
    main()
