"""广禄本两册取三层（拉丁转写、逐词汉字、汉译），交给 GPT 认。满译汉这条线自己用，不碰识别那条线（translation_flow.md 第 13 节）。

每页切两张图：横线以上的逐词对照、横线以下的汉译。断了重跑同一条命令就接着做。
用法：python scripts/gl3_ocr_run.py --pages 1:24-30,2:13 [--workers 4] [--stop-at 80]
  --pages 写成 册:PDF页，如 1:24-141,2:13-267（两册全部正文）
输出：05_translation/guanglu3/ocr/v册_p页.md，记录 runlog.csv。书在版权期，不进 git。
"""
import argparse
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import xmh_ocr_run as xr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PDF = {1: ROOT / "00_raw_sources" / "广禄_第一册_荒字档.pdf", 2: ROOT / "00_raw_sources" / "广禄_第二册_昃字档.pdf"}
BODY = {1: (24, 141), 2: (13, 267)}  # 正文 PDF 页，Claude 2026-11-30 翻过首尾页定的
G3 = ROOT / "05_translation" / "guanglu3"
OUT, IMG, LOGS = G3 / "ocr", G3 / "ocr" / "img", G3 / "ocr" / "logs"
PROMPT, RUNLOG = G3 / "prompt_ocr.md", G3 / "ocr" / "runlog.csv"
DPI = 250
lock = threading.Lock()


def parse(spec):
    out = []
    for part in spec.split(","):
        v, _, pages = part.partition(":")
        out += [(int(v), n) for n in xr.parse_pages(pages)]
    return out


def separator(a):
    """横线：一行里最长的连续深色段超过页宽 40%（第一册扫得发灰，线浅、只占页宽一半）。只在 25%–97% 高度里找。"""
    dark = a < 160
    h, w = a.shape
    for y in range(int(h * 0.25), int(h * 0.97)):
        row = dark[y]
        if row.sum() < w * 0.3:
            continue
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
        if (ends - starts).max() > w * 0.4:
            return y
    return None


def make_crops(doc, v, n):
    names = [IMG / f"v{v}_p{n:03d}_{s}.png" for s in ("top", "bottom")]
    if names[0].exists():
        return [p for p in names if p.exists()]
    pix = doc[n - 1].get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    y = separator(a)
    if y is None:
        Image.fromarray(a).save(names[0], optimize=True)
        return names[:1]
    Image.fromarray(a[:y]).save(names[0], optimize=True)
    Image.fromarray(a[y + 6:]).save(names[1], optimize=True)
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--model", default="gpt-6.2-sol")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--stop-at", type=float, default=80)
    ap.add_argument("--timeout", type=int, default=15)
    args = ap.parse_args()
    for d in (OUT, IMG, LOGS):
        d.mkdir(parents=True, exist_ok=True)
    docs = {v: pymupdf.open(p) for v, p in PDF.items()}
    todo = [(v, n) for v, n in parse(args.pages)
            if not ((OUT / f"v{v}_p{n:03d}.md").exists() and (OUT / f"v{v}_p{n:03d}.md").stat().st_size > 0)]
    print(f"{len(todo)} pages to do", flush=True)

    def job(vn):
        v, n = vn
        if xr.stop.is_set():
            return
        with lock:
            imgs = make_crops(docs[v], v, n)
        key = f"v{v}_p{n:03d}"
        xr.codex_page(key, imgs, PROMPT, OUT / f"{key}.md", LOGS / f"{key}.log", RUNLOG, args)

    with ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(job, todo))
    if xr.stop.is_set():
        print("STOPPED: weekly quota threshold or usage limit reached", flush=True)


if __name__ == "__main__":
    main()
