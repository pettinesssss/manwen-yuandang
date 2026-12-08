"""《新满汉大词典》扫描页切成分栏图，给模型转文字用。

每页：去掉页眉（书眉词头和页码那一行）以上的部分，按栏缝切成左右两栏，
每栏再在中间附近的行间空白处切成上下两半，放大 2 倍存灰度 PNG。
用法：python scripts/xmh_crop.py <PDF> <输出目录> <PDF页号...>
"""
import io
import sys
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image


def page_array(doc, n):
    pg = doc[n - 1]
    x = doc.extract_image(pg.get_images()[0][0])
    return np.asarray(Image.open(io.BytesIO(x["image"])).convert("L"))


def split_rows(ink, top, bottom):
    rows = ink[top:bottom].sum(1)
    mid = (bottom - top) // 2
    lo, hi = max(mid - 120, 0), min(mid + 120, len(rows))
    return top + lo + int(rows[lo:hi].argmin())


def crop_page(a):
    ink = a < 128
    h, w = ink.shape
    rows = ink.sum(1)
    band = rows[: int(h * 0.12)]
    rule = int(band.argmax())
    top = rule + 4 if band[rule] > w * 0.5 else 0
    cols = np.convolve(ink[top:].sum(0), np.ones(9) / 9, mode="same")
    lo, hi = int(w * 0.4), int(w * 0.6)
    gutter = lo + int(cols[lo:hi].argmin())
    yr = np.where(ink[top:].sum(1) > 0)[0]
    bottom = top + int(yr[-1]) + 4 if len(yr) else h
    return ink, top, min(bottom, h), gutter


def main():
    pdf, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf)
    for n in map(int, sys.argv[3:]):
        a = page_array(doc, n)
        ink, top, bottom, gutter = crop_page(a)
        for side, (x0, x1) in (("L", (0, gutter)), ("R", (gutter, a.shape[1]))):
            cut = split_rows(ink[:, x0:x1], top, bottom)
            for half, (y0, y1) in (("1", (top, cut)), ("2", (cut, bottom))):
                im = Image.fromarray(a[y0:y1, x0:x1])
                im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
                im.save(out / f"p{n:04d}_{side}{half}.png", optimize=True)
        print(n, "top", top, "bottom", bottom, "gutter", gutter)


if __name__ == "__main__":
    main()
