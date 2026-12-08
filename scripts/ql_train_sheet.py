"""抽查页：从 ql_train.jsonl 随机抽 40 面（每册原档最多 2 面），图和造出来的答案并排。
用法：uv run python scripts/ql_train_sheet.py [识别结果目录，默认 book_r4]   出到 01_data_prep/audit_samples/ql_train/index.html（不进 git）"""
import html
import os
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ql_fix as F  # noqa: E402
from book_ocr import load_results  # noqa: E402

OUT = F.ROOT / "01_data_prep/audit_samples/ql_train"
CSS = """<style>body{font:15px/1.6 "Microsoft YaHei",sans-serif;margin:16px;background:#f7f5f0}
section{display:grid;grid-template-columns:minmax(300px,45%) 1fr;gap:16px;background:#fff;border:1px solid #ddd;padding:12px;margin:14px 0}
img{width:100%}.t{font:15px/2 Consolas,monospace}b.y{color:#146c2e;font-weight:400}b.f{background:#fde68a;font-weight:400}s{color:#aaa;text-decoration:none}</style>"""


def paint(r, old):
    """绿：算数；黄底：照乾隆本改过的（悬停看模型原来写的）；灰：不算数。"""
    label, out, at = r["label"], [], 0
    for a, b in r["spans"]:
        if a >= len(label):
            break
        out.append(f"<s>{html.escape(label[at:a])}</s>")
        w = html.escape(label[a:b])
        out.append(f'<b class="f" title="模型原来写 {html.escape(old[a])}">{w}</b>' if a in old else f'<b class="y">{w}</b>')
        at = b
    return "".join(out) + f"<s>{html.escape(label[at:])}</s>"


def fixed_at(label, text):
    """{标签里的起点: 模型原来写的词}。改词不增删词，所以按空白和标点切开以后一一对应。"""

    new, old = (list(re.finditer(r"[^\s\[\].,;:○*]+", s)) for s in (label, text))
    if len(new) != len(old):
        return {}
    return {n.start(): o.group() for n, o in zip(new, old) if n.group() != o.group()}


def main():
    recs, res, by = F.load("ql_train.jsonl"), load_results(sys.argv[1] if len(sys.argv) > 1 else F.ROOT / "03_ocr_outputs/book_r4"), {}
    random.Random(20261203).shuffle(recs)
    for r in recs:
        by.setdefault(r["leaf"], []).append(r)
    pick = [r for rs in by.values() for r in rs[:2]]
    pick = sorted(random.Random(1).sample(pick, min(40, len(pick))), key=lambda r: r["page_1969"])
    OUT.mkdir(parents=True, exist_ok=True)
    H = ['<!doctype html><html lang="zh"><meta charset="utf-8"><title>造出来的训练答案</title>', CSS,
         "<h1>造出来的训练答案，抽查 40 面</h1><p><b class='y'>绿</b>：训练时算数的词。<b class='f'>黄底</b>：模型认错、照乾隆本改过的，鼠标停上去看原来写的。"
         "<s>灰</s>：不算数（乾隆本对不上、涂掉的字、标点）。</p>"]
    for r in pick:
        src = os.path.relpath(F.ROOT / r["image"], OUT).replace(os.sep, "/")
        H.append(f"<section><img loading='lazy' src='{src}'><div><h3>第 {r['page_1969']} 页 {r['leaf']}</h3>"
                 f"<div class='t'>{paint(r, fixed_at(r['label'], res[r['page_1969']]['text']))}</div></div></section>")
    (OUT / "index.html").write_text("\n".join(H), encoding="utf-8")
    print(f"{len(pick)} 面 → {OUT / 'index.html'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
