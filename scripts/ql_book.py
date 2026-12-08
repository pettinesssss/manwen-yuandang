"""40 册译文逐页对到乾隆本《满文老档》（2026-12-07 制作人同意，做法 Claude 定）。

用法：python scripts/ql_book.py align [--jobs 8] [--book 張字]   逐页对齐，出 run/<册>/ql.jsonl
      python scripts/ql_book.py names                            专名、地名按乾隆本写法查译名对不对得上，出 run/ql_names.html、ql_names.csv

align：拿翻译用的底稿（run/<册>/input/<页>.txt）用 ql_fix.compare 找乾隆本同一段、逐词对齐（和造定稿转写同一套比对），
  再把译文逐词那层（gloss）的词对到底稿的词上。每页一行：
  {"key", "grade": A/B/C, "q": {gloss 词号: [操作, 乾隆本的词...]}, "var": [[操作, 原档的词, 乾隆本的词], ...]}
  操作：same 一样、spell 只是写法不同、sub 换了词、g_only 乾隆本没有、q_only 乾隆本多出来。var 只收 sub、g_only、q_only，挨着的几个合成一条，是成书"乾隆本异文"那层的料。
names：译文 names 里报的每个专名，取乾隆本对上的写法（g'ai jeo、giya jing……）当钥匙，同一把钥匙下汉字写法按次数排；
  某处的写法和这把钥匙下的大多数不一样、而和同一个满文词别的钥匙下的大多数一样的，列为"像是认错了地方"。只列，不改。
"""
import argparse
import csv
import html
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ql_fix as F  # noqa: E402
from ql_index import SEARCH_MAP as SMAP  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "05_translation" / "run"
SHOW = {"huang": "荒字", "ze": "昃字"}


def books():
    return ["huang", "ze"] + [r["ce"] for r in csv.DictReader(open(ROOT / "01_data_prep" / "ce_list.csv", encoding="utf-8"))
                              if r["ce"] not in ("荒字", "昃字")]


def nk(w):
    return unicodedata.normalize("NFC", str(w).lower()).strip("*〔〕?").replace("〔?〕", "")


def page_job(args):
    b, key = args
    d = RUN / b
    text = (d / "input" / f"{key}.txt").read_text(encoding="utf-8").replace("〔?〕", "")
    gl = json.loads((d / "out" / f"{key}.json").read_text(encoding="utf-8")).get("gloss", [])
    seq, ops, grade = F.compare(text)
    rec = {"key": key, "grade": grade, "q": {}, "var": []}
    if not ops:
        return rec
    s2q = {}
    run = None  # 挨着的改动合成一条（2026-12-08 拼书时改，原来一个词一条读不懂）
    for op, gi, qw in ops + [("same", [], [])]:
        for k in gi:
            s2q[k] = [op] + qw
        if op in ("sub", "g_only", "q_only"):
            run = run or [[], []]
            run[0] += [seq[k]["w"] for k in gi]
            run[1] += qw
        elif run:
            g, q = " ".join(run[0]), " ".join(run[1])
            rec["var"].append(["sub" if g and q else "g_only" if g else "q_only", g, q])
            run = None
    sw = [nk(t["w"]) for t in seq]
    gw = [nk(g.get("tok", "")) for g in gl]
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, gw, sw, autojunk=False).get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                if j1 + k in s2q:
                    rec["q"][i1 + k] = s2q[j1 + k]
    return rec


def align(jobs, only):
    todo = []
    for b in books():
        if only and SHOW.get(b, b) != only:
            continue
        for f in sorted((RUN / b / "out").glob("*.json")):
            if (RUN / b / "input" / f"{f.stem}.txt").exists():
                todo.append((b, f.stem))
    print(f"{len(todo)} 页", flush=True)
    out = defaultdict(list)
    with ProcessPoolExecutor(jobs, initializer=F._init) as ex:
        for n, ((b, _), rec) in enumerate(zip(todo, ex.map(page_job, todo, chunksize=4)), 1):
            out[b].append(rec)
            if n % 500 == 0:
                print(f"{n} / {len(todo)}", flush=True)
    for b, recs in out.items():
        with open(RUN / b / "ql.jsonl", "w", encoding="utf-8") as fo:
            for r in recs:
                fo.write(json.dumps(r, ensure_ascii=False) + chr(10))
        g = Counter(r["grade"] for r in recs)
        mapped = sum(len(r["q"]) for r in recs)
        print(f"{SHOW.get(b, b)}：{len(recs)} 页，A {g['A']} B {g['B']} C {g['C']}；对上乾隆本的词 {mapped}，异文 {sum(len(r['var']) for r in recs)} 条")


def skel(w):
    return w.replace(" ", "").replace("'", "").translate(SMAP)


def qkey(q):
    return " ".join(q[1:]).replace('"', "'").lower()


def names():
    occ = []  # (册, 页, 词号, 满文, 乾隆本写法, 类型, 汉字)
    for b in books():
        f = RUN / b / "ql.jsonl"
        if not f.exists():
            continue
        for ln in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(ln)
            if r["grade"] == "C":
                continue
            d = json.loads((RUN / b / "out" / f"{r['key']}.json").read_text(encoding="utf-8"))
            gl = d.get("gloss", [])
            for n in d.get("names", []):
                i, zh = n.get("i"), str(n.get("zh") or "").strip()
                q = r["q"].get(str(i))
                if not isinstance(i, int) or not (0 <= i < len(gl)) or not zh or not q or q[0] not in ("same", "spell", "minor", "sub") or len(q) < 2:
                    continue
                tok, qk = nk(gl[i].get("tok", "")), qkey(q)
                st, sq = skel(tok), skel(qk)
                # 只看乾隆本写得和原档不一样、但又像是同一个词的（ginjeo → g'ai jeo）：一样的乾隆本没给新消息，差太远的多半是对错了位
                if st == sq or SequenceMatcher(None, st, sq).ratio() < 0.5:
                    continue
                occ.append((SHOW.get(b, b), r["key"], i, tok, qk, n.get("type", ""), zh))
    byq = defaultdict(Counter)
    for o in occ:
        byq[o[4]][o[6]] += 1
    bytok = defaultdict(set)
    for o in occ:
        bytok[o[3]].add(o[4])
    flags = []
    for o in occ:
        ce, key, i, tok, q, typ, zh = o
        c = byq[q]
        top, tn = c.most_common(1)[0]
        tot = sum(c.values())
        if zh == top or tn < 3 or tn / tot < 0.6 or zh in top or top in zh:
            continue
        # 这种写法是同一个满文词另一把乾隆本钥匙下的大多数 → 像是认错了地方（ginjeo 写成錦州、乾隆本那里是 g'ai jeo）
        other = [q2 for q2 in bytok[tok] if q2 != q and byq[q2].most_common(1)[0][0] == zh]
        flags.append({"ce": ce, "page": key, "i": i, "tok": tok, "ql": q, "type": typ, "zh": zh, "want": top,
                      "share": f"{tn}/{tot}", "kind": "认错地方" if other else "乾隆本另写", "other": " / ".join(other)})
    flags.sort(key=lambda x: (x["kind"] != "认错地方", x["ql"], x["ce"], x["page"]))
    with open(RUN / "ql_names.csv", "w", encoding="utf-8-sig", newline="") as fo:
        w = csv.DictWriter(fo, fieldnames=list(flags[0].keys()) if flags else ["ce"])
        w.writeheader()
        w.writerows(flags)
    k = Counter(x["kind"] for x in flags)
    rows = "".join(f"<tr><td>{html.escape(x['kind'])}</td><td>{x['ce']} {x['page']}</td><td>{html.escape(x['tok'])}</td>"
                   f"<td>{html.escape(x['ql'])}</td><td><b>{html.escape(x['zh'])}</b></td><td>{html.escape(x['want'])}（{x['share']}）</td>"
                   f"<td>{html.escape(x['other'])}</td></tr>" for x in flags)
    page = ("<!doctype html><meta charset='utf-8'><title>专名对乾隆本</title><style>body{font:14px/1.6 'Microsoft YaHei';margin:20px}"
            "td,th{border:1px solid #ddd;padding:3px 8px}table{border-collapse:collapse}</style>"
            f"<h2>专名按乾隆本写法查（{len(occ)} 处专名乾隆本写法和原档不同；列出 {len(flags)} 处：认错地方 {k['认错地方']}、乾隆本另写 {k['乾隆本另写']}）</h2>"
            "<p>乾隆本写法当钥匙：同一个乾隆本写法下，译文多数写的是右边那种。<b>认错地方</b> = 这里的写法是同一个满文词在别处（乾隆本写法不同）的译法，"
            "像 ginjeo 在乾隆本作 g'ai jeo 的地方译成了錦州。<b>乾隆本另写</b> = 和这个乾隆本写法下的多数译法不同。只收乾隆本写得和原档不一样、又像同一个词的地方。</p>"
            "<table><tr><th>类别</th><th>位置</th><th>原档满文</th><th>乾隆本作</th><th>译文写</th><th>这个乾隆本写法下多数写</th><th>这种译文写法多见于</th></tr>"
            + rows + "</table>")
    (RUN / "ql_names.html").write_text(page, encoding="utf-8")
    print(f"乾隆本写法和原档不同的专名 {len(occ)} 处；列出 {len(flags)}：{dict(k)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["align", "names"])
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--book", default="")
    a = ap.parse_args()
    align(a.jobs, a.book) if a.cmd == "align" else names()
