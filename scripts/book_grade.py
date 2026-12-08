"""全书识别稿和乾隆本比对、分 A/B/C，按原档册号出报告（v2.1 第 4 步、10.4）。

用法：uv run python scripts/book_grade.py <识别结果目录> [出目录] [--base 上一遍目录] [--jobs N]
  默认出到 04_diff_and_qa/diff_reports/<识别结果目录名>/：index.html（双击打开）、每册原档一个 ce_XX.html、每页分级.csv
  --base：新目录只重认了一部分页时用，没重认的页拿上一遍的稿；再和上一遍的 每页分级.csv 比，训练见过的页和没见过的分开数
比对、权重、分级线全用 ql_align.py 的（A ≥ 90%、B、C 找不到）。识别稿里的占位符这样处理：
涂掉的字拿出去，补写的字照留，[UNCLEAR] 当残缺、乾隆本多出来的字不计分。
写到上限被截断、同一串词反复出现的页标"像是陷进重复"（规则 Claude 定）。
"""
import argparse
import csv
import html
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ql_align as A  # noqa: E402
from book_ocr import MANIFEST, load_results  # noqa: E402
from ql_index import GAP, Qianlong, fmt_loc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "04_diff_and_qa/diff_reports"
TOK = re.compile(r"\[\s*(DEL2?|INSERT|PASTE)\s*:|\[\s*(DEL|UNCLEAR|PASTE|BLANK|INSERT)\s*\]|\]|[^\s\[\].,;:○*]+")
REPEAT_N, REPEAT_TIMES = 5, 4  # 连着 5 个词的同一串出现 4 次以上


def ocr_tokens(text):
    """识别稿 → ql_align 用的词流（kind：word 照常比、unc 残缺、del 涂掉的字）。
    括号没配对的：多出来的收尾不管，没收尾的算到页末。"""
    out, stack, grp = [], [], 0
    for m in TOK.finditer(text):
        op, whole, t = m.group(1), m.group(2), m.group(0)
        if op:
            if op.startswith("DEL") and "del" not in stack:
                grp += 1
            stack.append("del" if op.startswith("DEL") else "ins" if op == "INSERT" else "keep")
        elif whole:
            if whole == "UNCLEAR" and "del" not in stack:
                out.append({"w": A.UNC, "kind": "unc", "ins": False, "star": False, "grp": 0, "bp": 0, "ln": 0})
        elif t == "]":
            if stack:
                stack.pop()
        else:
            w = A.clean_word(t)
            if w and not re.search(r"\d", w):
                d = "del" in stack
                out.append({"w": w, "kind": "del" if d else "word", "ins": "ins" in stack, "star": False,
                            "grp": grp if d else 0, "bp": 0, "ln": 0, "at": m.span()})
    return out


def looping(words):
    c = Counter(tuple(words[i:i + REPEAT_N]) for i in range(len(words) - REPEAT_N + 1))
    return bool(c) and c.most_common(1)[0][1] >= REPEAT_TIMES


CLS = {"same": "", "minor": "m", "spell": "m", "merge": "m", "split": "m", "unc_skip": "u", "unc_absorb": "u",
       "gap_skip": "u", "gap_absorb": "u"}


def spans(pieces):
    """[(词, 类)] → html，连着同类的并成一段。"""
    out, run, cls = [], [], None
    for w, c in pieces + [("", None)]:
        if c != cls and run:
            t = html.escape(" ".join(run))
            out.append(f'<i class="{cls}">{t}</i>' if cls else t)
            run = []
        cls = c
        if w:
            run.append(w)
    return " ".join(out)


def grade_page(rec, ql):
    toks = ocr_tokens(rec["text"])
    res = A.compare_face({"toks": toks}, ql)
    seq, best = res["seq"], res["best"]
    plain = [t["w"] for t in seq if t["kind"] == "word"]
    row = {"1969页": rec["page"], "册": rec["vol"], "原档": rec["ce"], "分级": "C", "相似度": "", "识别词数": len(plain),
           "比上的词数": "", "指纹票数": "", "乾隆本起": "", "乾隆本止": "", "改动词数": "", "写法差别": "",
           "涂掉的字": sum(t["kind"] == "del" for t in toks), "补写的字": sum(t["ins"] for t in toks),
           "残缺": sum(t["kind"] == "unc" for t in toks), "说明": ""}
    note, g, q = [], [(t["w"], "") for t in seq], []
    if rec.get("finish") == "length" or looping(plain):
        note.append("像是陷进重复，这页认坏了")
    if best is None:
        note.append("乾隆本里找不到候选" if plain else "没认出字")
    else:
        found = A.located(best, res["cands"])
        row.update({"分级": A.grade(best["sim"], best["compared"], found), "相似度": f"{best['sim']:.3f}",
                    "比上的词数": best["compared"],
                    "指纹票数": "/".join([str(best["votes"])] + [str(c["votes"]) for c in res["cands"] if c is not best])})
        if best["compared"] < A.MIN_WORDS:
            note.append(f"能比的词只有 {best['compared']} 个，太短对不准")
        elif row["分级"] == "C":
            note.append("乾隆本里找不到对应")
        elif best["sim"] < A.C_SIM:
            note.append("位置找得准，但一半以上对不上")
        if row["分级"] != "C":
            ops = best["ops"]
            ks = [k for _, _, qj in ops for k in qj]
            if ks:
                row["乾隆本起"], row["乾隆本止"] = (fmt_loc(*ql.where(f(ks))[1:]) for f in (min, max))
            row["改动词数"] = sum(op in A.FULL_OPS for op, _, _ in ops)
            row["写法差别"] = sum(op in ("minor", "spell", "merge", "split") for op, _, _ in ops)
            g, q = [], []
            for op, gi, qj in ops:
                c = CLS.get(op, "f")
                g += [(seq[i]["w"], c) for i in gi]
                if op != "q_edge":
                    q += [("---" if ql.toks[k][0] == GAP else ql.toks[k][0], c) for k in qj]
    row["说明"] = "；".join(note)
    return row, {"g": spans(g), "q": spans(q), "t": html.escape(rec["text"])}


_QL = None


def _init():
    global _QL
    _QL = Qianlong()


def _work(rec):
    return grade_page(rec, _QL)


def grade_all(recs, jobs):
    if jobs <= 1:
        ql = Qianlong()
        return [grade_page(r, ql) for r in recs]
    with ProcessPoolExecutor(jobs, initializer=_init) as ex:
        return list(ex.map(_work, recs, chunksize=8))


CSS = """<style>body{font:14px/1.6 "Microsoft YaHei",sans-serif;margin:0;background:#fbfaf7;color:#222}
header,main{padding:14px 24px}h1{font-size:20px;margin:0 0 6px}.mut{color:#6b6b6b}table{border-collapse:collapse;background:#fff}
th,td{border:1px solid #e3e0d8;padding:5px 9px;text-align:right}th{background:#f3f1ec}td.l,th.l{text-align:left}
.A{color:#2e7d32}.B{color:#b26a00}.C{color:#b3261e}i{font-style:normal}i.f{color:#b3261e;background:#fde2df}
i.m{color:#2f6f9f}i.u{color:#888;background:#eee}.bar{height:10px;display:flex;width:220px}.bar span{display:block;height:10px}
#wrap{display:grid;grid-template-columns:210px minmax(300px,44%) 1fr;height:calc(100vh - 112px)}
#list{overflow:auto;border-right:1px solid #e3e0d8;background:#fff}#list div{padding:3px 12px;cursor:pointer}
#list div.on{background:#fde68a}#pic{overflow:auto;background:#eee}#pic img{width:100%}#txt{overflow:auto;padding:12px 18px}
.t{font:15px/1.9 Consolas,monospace;background:#fff;border:1px solid #e3e0d8;padding:8px 12px;margin:4px 0 14px}</style>"""

CE_PAGE = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>__TITLE__</title>__CSS__
<header><h1><a href="index.html">全书</a> › __TITLE__</h1><span class="mut">左边选页（上下方向键也行），中间看图，右边看识别稿和乾隆本。
<i class="f">红</i>是两边对不上，<i class="m">蓝</i>是写法差别，<i class="u">灰</i>是残缺或乾隆本缺文。</span>
<label><input type="checkbox" value="A" checked> A</label> <label><input type="checkbox" value="B" checked> B</label>
<label><input type="checkbox" value="C" checked> C</label></header>
<div id="wrap"><div id="list"></div><div id="pic"></div><div id="txt"></div></div>
<script>
const D=__DATA__, L=document.getElementById("list"), $=id=>document.getElementById(id);
let cur=null;
function show(k){
  cur=k; const d=D[k], r=d.r, g=r["分级"];
  [...L.children].forEach(e=>{const on=e.dataset.k==k; e.classList.toggle("on",on); if(on) e.scrollIntoView({block:"nearest"})});
  $("pic").innerHTML=`<img src="${d.img}">`; $("pic").scrollTop=0;
  $("txt").innerHTML=`<b class="${g}">${g} 级</b> 第 ${r["1969页"]} 页，识别 ${r["识别词数"]} 词`
    +(r["改动词数"]!==""?`，对不上 ${r["改动词数"]} 词，写法差别 ${r["写法差别"]} 处`:"")
    +(r["说明"]?`<br><span class="C">${r["说明"]}</span>`:"")
    +`<p>识别稿（拿掉了涂掉的字和标点）<div class="t">${d.g}</div>`
    +(d.q?`乾隆本 ${r["乾隆本起"]} 到 ${r["乾隆本止"]}<div class="t">${d.q}</div>`:"")
    +`模型原样写的<div class="t">${d.t}</div>`;
}
function draw(){
  const s=new Set([...document.querySelectorAll("header input:checked")].map(x=>x.value));
  L.innerHTML="";
  D.forEach((d,k)=>{
    const r=d.r; if(!s.has(r["分级"])) return;
    const e=document.createElement("div"); e.dataset.k=k;
    e.innerHTML=`<b class="${r["分级"]}">${r["分级"]}</b> 第 ${r["1969页"]} 页 <span class="mut">${r["相似度"]?Math.round(r["相似度"]*100)+"%":""}</span>`;
    e.onclick=()=>show(k); L.append(e);
  });
  if(L.firstChild) show(+L.firstChild.dataset.k);
}
document.querySelectorAll("header input").forEach(x=>x.onchange=draw);
document.onkeydown=e=>{
  const s={ArrowDown:"nextSibling",ArrowUp:"previousSibling"}[e.key]; if(!s) return;
  e.preventDefault();
  const c=[...L.children].find(x=>x.dataset.k==cur); if(c&&c[s]) show(+c[s].dataset.k);
};
draw();
</script></html>"""


def seen_pages():
    """训练用过的页：乾隆本造的答案加广禄本两册的训练页。模型在这些页上会偏好看。"""
    return {json.loads(ln)["page_1969"] for f in ("ql_train", "train")
            for ln in (ROOT / f"01_data_prep/datasets/{f}.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()}


def moves(old, new, pages):
    """old、new：{页码: 每页分级的一行}。回这些页上两遍各级页数、陷进重复页数、谁变谁。"""
    ps = [p for p in pages if p in old and p in new]
    g = [Counter(d[p]["分级"] for p in ps) for d in (old, new)]
    bad = [sum("陷进重复" in d[p]["说明"] for p in ps) for d in (old, new)]
    return len(ps), g, bad, Counter(old[p]["分级"] + new[p]["分级"] for p in ps)


def print_moves(base, rows, redone):
    old = {int(r["1969页"]): r for r in csv.DictReader(open(REPORTS / base.name / "每页分级.csv", encoding="utf-8-sig"))}
    new = {int(r["1969页"]): r for r in rows}
    seen = seen_pages()
    for name, ps in (("全书", new), ("重认的页", redone), ("  训练见过的", redone & seen), ("  训练没见过的", redone - seen)):
        n, (a, b), bad, mv = moves(old, new, ps)
        print(f"{name} {n} 页：" + "，".join(f"{k} {a[k]}→{b[k]}" for k in "ABC") + f"，陷进重复 {bad[0]}→{bad[1]}；"
              f"升级 {mv['BA'] + mv['CA'] + mv['CB']} 页，降级 {mv['AB'] + mv['AC'] + mv['BC']} 页")


def write_reports(out, pairs, todo, title="全书第一轮识别"):
    """pairs：[(row, 比对 html, 图路径)]，按页码排。todo：{原档: 该认的页数}。"""
    out.mkdir(parents=True, exist_ok=True)
    rows = [p[0] for p in pairs]
    with open(out / "每页分级.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    by = {}
    for r, d, img in pairs:
        by.setdefault(r["原档"], []).append({"r": r, "img": os.path.relpath(ROOT / "01_data_prep" / img, out).replace(os.sep, "/"), **d})
    H = ['<!doctype html><html lang="zh"><meta charset="utf-8"><title>' + title + '</title>', CSS,
         f"<header><h1>{title}，和乾隆本比</h1><span class='mut'>A：和乾隆本九成以上一样。"
         "B：找到了对应的一段，但对不上的多，可能认错，也可能乾隆本改过。C：乾隆本里找不到，或字太少。点册名看每一页。</span></header>"
         "<main><table><tr><th class='l'>原档</th><th>1969 版页</th><th>该认</th><th>认了</th><th>A</th><th>B</th><th>C</th>"
         "<th class='l'>比例</th><th>相似度中位（不含 C）</th><th>陷进重复</th></tr>"]
    tot = Counter()
    for k, (ce, ds) in enumerate(by.items(), 1):
        g = Counter(d["r"]["分级"] for d in ds)
        bad = sum("陷进重复" in d["r"]["说明"] for d in ds)
        sims = sorted(float(d["r"]["相似度"]) for d in ds if d["r"]["分级"] != "C")
        name = f"ce_{k:02d}.html"
        data = json.dumps(ds, ensure_ascii=False).replace("</", "<\\/")
        (out / name).write_text(CE_PAGE.replace("__TITLE__", html.escape(ce)).replace("__CSS__", CSS).replace("__DATA__", data),
                                encoding="utf-8")
        bar = "".join(f"<span style='width:{100 * g[x] / len(ds):.1f}%;background:{c}'></span>"
                      for x, c in (("A", "#2e7d32"), ("B", "#e6a23c"), ("C", "#b3261e")))
        mid = f"{sims[len(sims) // 2]:.0%}" if sims else ""
        H.append(f"<tr><td class='l'><a href='{name}'>{html.escape(ce)}</a></td><td>{ds[0]['r']['1969页']}–{ds[-1]['r']['1969页']}</td>"
                 f"<td>{todo.get(ce, '')}</td><td>{len(ds)}</td><td class='A'>{g['A']}</td><td class='B'>{g['B']}</td>"
                 f"<td class='C'>{g['C']}</td><td><div class='bar'>{bar}</div></td><td>{mid}</td><td>{bad or ''}</td></tr>")
        tot.update(g)
        tot["bad"] += bad
    H.append(f"<tr><th class='l'>合计</th><th></th><th>{sum(todo.values())}</th><th>{len(rows)}</th><th>{tot['A']}</th>"
             f"<th>{tot['B']}</th><th>{tot['C']}</th><th></th><th></th><th>{tot['bad']}</th></tr></table></main></html>")
    (out / "index.html").write_text("\n".join(H), encoding="utf-8")
    return tot


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--base", type=Path)
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    src = Path(a.src)
    out = Path(a.out) if a.out else REPORTS / src.name
    got = load_results(src)
    recs = [r for _, r in sorted({**(load_results(a.base) if a.base else {}), **got}.items())]
    if not recs:
        sys.exit(f"{src} 里还没有识别结果")
    todo = Counter(r["ce"] for r in csv.DictReader(open(MANIFEST, encoding="utf-8-sig")) if r["file"] and r["blank"] == "0")
    res = grade_all(recs, a.jobs)
    tot = write_reports(out, [({**row, "模型": rec["model"]}, d, rec["image"]) for (row, d), rec in zip(res, recs)], todo,
                        *(["全书重认以后"] if a.base else []))
    print(f"认了 {len(recs)} / {sum(todo.values())} 页：A {tot['A']}、B {tot['B']}、C {tot['C']}，"
          f"陷进重复 {tot['bad']} 页\n→ {out / 'index.html'}")
    if a.base:
        print_moves(a.base, [row for row, _ in res], set(got))


if __name__ == "__main__":
    main()
