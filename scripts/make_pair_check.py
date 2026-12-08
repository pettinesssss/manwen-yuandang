"""配对检查页：左边 1969 版单页图，右边广禄本转写标签。双击 HTML 用浏览器看。

用法：uv run python scripts/make_pair_check.py <gold 目录>
读 <gold>/pairs.csv、problems.csv，写 <gold>/配对检查.html（图用相对路径指到 01_data_prep/pages_clean）。
"""
import csv
import html
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    gold = Path(sys.argv[1])
    rows = list(csv.DictReader(open(gold / "pairs.csv", encoding="utf-8-sig")))
    probs = list(csv.DictReader(open(gold / "problems.csv", encoding="utf-8-sig")))
    ok = [r for r in rows if r["ok"]]
    rel = os.path.relpath(ROOT / "01_data_prep", gold).replace("\\", "/")

    # 字数/墨迹比，离中位数最远的几面最可能配错
    for r in ok:
        r["ratio"] = int(r["chars"]) / max(float(r["ink"] or 0), 1e-4)
    med = sorted(r["ratio"] for r in ok)[len(ok) // 2] if ok else 1
    odd = sorted(ok, key=lambda r: -abs(__import__("math").log(r["ratio"] / med)))[:10]
    random.seed(20261130)
    pick = random.sample(ok, min(5, len(ok)))

    def card(r, tag=""):
        img = f'{rel}/{r["image"]}'
        lab = html.escape(r["label"])
        for w in sorted(set(r["star_words"].split()), key=len, reverse=True):
            if w:
                lab = lab.replace(html.escape(w), f"<u>{html.escape(w)}</u>")
        return (f'<div class="pair" id="p{r["vol"]}_{r["side"]}"><div class="img"><a href="{img}" target="_blank">'
                f'<img loading="lazy" src="{img}"></a></div><div class="txt"><div class="meta">{tag}'
                f'1969 版第 <b>{r["page_1969"]}</b> 页 ｜ {r["ce"]} 原档叶 <b>{html.escape(r["side"])}</b> ｜ '
                f'广禄本第{r["vol"]}册书第 {r["book_pages"]} 页 ｜ {r["chars"]} 字 ｜ '
                f'{ {"val": "<b>验证集</b>", "train": "训练集"}.get(r.get("split"), "") }</div>'
                f'<div class="lab">{lab}</div></div></div>')

    parts = [f"""<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>广禄本配对检查</title>
<style>
body{{font-family:"Microsoft YaHei",sans-serif;margin:16px;background:#fafafa;color:#222}}
h2{{border-bottom:2px solid #888;padding-bottom:4px;margin-top:32px}}
.pair{{display:flex;gap:16px;background:#fff;border:1px solid #ccc;margin:12px 0;padding:8px}}
.img{{flex:0 0 46%}} .img img{{width:100%;border:1px solid #ddd}}
.txt{{flex:1}} .meta{{color:#555;font-size:14px;margin-bottom:8px}}
.lab{{font-family:Consolas,"Courier New",monospace;font-size:16px;line-height:1.7;white-space:pre-wrap}}
.tag{{background:#c62;color:#fff;padding:1px 6px;margin-right:6px;border-radius:3px}}
table{{border-collapse:collapse;font-size:14px}} td,th{{border:1px solid #bbb;padding:3px 6px;vertical-align:top}}
</style></head><body>
<h1>广禄本转写 ↔ 1969 版单页图 配对检查</h1>
<p>共 {len(rows)} 面，配上 <b>{len(ok)}</b> 面，没配上或要看的 {len(probs)} 条（在第三节），
其中"两位裁判意见不一致，待查"的 <b>{sum(1 for p in probs if p["what"].startswith("两位裁判"))}</b> 条（排在第三节最前；同一处跨两面时每面各列一条）、
<b>{sum(1 for r in rows if "两位裁判" in r["flags"])}</b> 面（这些面不进训练）。
右边是训练标签：符号已换成占位符（[DEL: …] 涂掉的字、[DEL2: …] 改第二遍、[INSERT: …] 后加的字、[UNCLEAR] 残缺），
带下划线的词在广禄本里打了 *。点左边的图可以放大。</p>
<p><b>怎么查：</b>看左边照片和右边文字是不是同一面。满文从左往右一列一列竖着写，右边文字的开头应该对得上照片最左边那一列的开头，
结尾对得上最右边那一列的结尾；看不懂满文也可以比"长短"：照片字多，右边字也多。</p>
<h2>一、随机抽的 5 对</h2>"""]
    parts += [card(r, '<span class="tag">抽查</span>') for r in pick]
    parts.append("<h2>二、字数和墨迹量最对不上的 10 对（最可能配错）</h2>")
    parts += [card(r, '<span class="tag">可疑</span>') for r in odd]
    parts.append("<h2>三、没配上或要人看的</h2><table><tr><th>什么问题</th><th>在哪</th><th>开头几个词／两位裁判怎么裁</th></tr>")
    parts += [f"<tr><td>{html.escape(p['what'])}</td><td>{html.escape(p['where'])}</td><td>{html.escape(p['detail'])}</td></tr>"
              for p in sorted(probs, key=lambda p: not p["what"].startswith("两位裁判"))]  # 两位裁判不一致的排最前
    parts.append("</table><h2>四、全部配上的</h2>")
    parts += [card(r) for r in ok]
    parts.append("</body></html>")
    out = gold / "配对检查.html"
    out.write_text("\n".join(parts), encoding="utf-8")
    print(f"→ {out}")


if __name__ == "__main__":
    main()
