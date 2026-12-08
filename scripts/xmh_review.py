"""出词典转文字的对照页：左边扫描图（四块），右边 GPT 认出来的字。

用法：python scripts/xmh_review.py [页号...]   不给页号就随机抽 10 页
输出：05_translation/xmh/review.html，双击用浏览器打开
"""
import html
import re
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OCR = ROOT / "05_translation" / "xmh" / "ocr"
OUT = ROOT / "05_translation" / "xmh" / "review.html"


def main():
    done = sorted(int(p.stem[1:]) for p in OCR.glob("p[0-9][0-9][0-9][0-9].md") if p.stat().st_size)
    pages = [int(x) for x in sys.argv[1:]] or sorted(random.sample(done, min(10, len(done))))
    parts = ["<!doctype html><meta charset='utf-8'><title>词典转文字对照</title><style>"
             "body{font-family:sans-serif;margin:16px;background:#f6f6f4}"
             "section{display:flex;gap:16px;margin-bottom:40px;background:#fff;padding:12px}"
             ".img{flex:1;display:grid;grid-template-columns:1fr 1fr;gap:4px;align-content:start}"
             ".img img{width:100%;border:1px solid #ccc}"
             "pre{flex:1;white-space:pre-wrap;font-size:15px;line-height:1.6;margin:0}"
             "h2{margin:0 0 8px}mark{background:#ffe08a}</style>",
             "<h1>词典转文字对照</h1><p>左边是扫描图（左栏上、右栏上、左栏下、右栏下），右边是 GPT 认出来的字。"
             "黄底是它标了拿不准的地方。随便挑几条，对着左边看字对不对。</p>"]
    for n in pages:
        txt = (OCR / f"p{n:04d}.md").read_text(encoding="utf-8")
        body = html.escape(txt)
        body = re.sub(r"〔\?[^〕]*〕", lambda m: f"<mark>{m.group(0)}</mark>", body)
        imgs = "".join(f"<img src='ocr/img/p{n:04d}_{s}.png'>" for s in ("L1", "R1", "L2", "R2"))
        parts.append(f"<section><div class='img'><h2>PDF 第 {n} 页（书第 {n - 123} 页）</h2><span></span>{imgs}</div>"
                     f"<pre>{body}</pre></section>")
    OUT.write_text("\n".join(parts), encoding="utf-8")
    print(OUT, pages)


if __name__ == "__main__":
    main()
