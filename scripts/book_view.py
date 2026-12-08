"""成书本机预览：06_release_md 的 Markdown 转成网页，出在 06_release_md/_预览/（2026-12-08，Claude 写）。

用法：uv run --no-project --with markdown python scripts/book_view.py
      然后双击 06_release_md/_预览/README.html。锚点和 GitHub 一样（标题小写、空格变 -、去标点），链接 .md 换成 .html。
"""
import re
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "06_release_md"
DST = SRC / "_预览"
CSS = ("body{font:16px/1.8 'Microsoft YaHei',sans-serif;max-width:1000px;margin:20px auto;padding:0 20px;color:#222}"
       "h2{border-top:1px solid #ddd;padding-top:14px;margin-top:28px;font-size:19px}table{border-collapse:collapse}"
       "td,th{border:1px solid #ddd;padding:3px 8px}code{background:#f3f3f3;padding:0 3px}sup{color:#c00;font-size:11px}"
       "details{background:#fafafa;padding:4px 10px;margin:6px 0}summary{cursor:pointer;color:#555}")


def slug(value, sep):
    return re.sub(r"[^\w\- ]", "", value.lower()).replace(" ", "-")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    md = markdown.Markdown(extensions=["tables", "toc", "md_in_html"], extension_configs={"toc": {"slugify": slug}})
    n = 0
    for f in SRC.rglob("*.md"):
        if DST in f.parents:
            continue
        html = md.reset().convert(f.read_text(encoding="utf-8"))
        html = re.sub(r'href="([^"#]+)\.md(#[^"]*)?"', lambda m: f'href="{m.group(1)}.html{m.group(2) or ""}"', html)
        out = DST / f.relative_to(SRC).with_suffix(".html")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(f"<!doctype html><meta charset='utf-8'><title>{f.stem}</title><style>{CSS}</style>{html}", encoding="utf-8")
        n += 1
    print(f"{n} 个文件 → {DST}")


if __name__ == "__main__":
    main()
