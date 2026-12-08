"""《荒字》《昃字》翻译用的底稿对不对：和识别线的广禄本转写、原档图认出来的稿逐词比（v2_1.md 10.7 第 1 条，做法 Claude 定）。

用法：uv run python scripts/tr_src_check.py [--jobs N]     比对，出清单和核对页，不动译文
      uv run python scripts/tr_src_check.py --apply        把订正换上去：要重翻的页旧译文、旧卡、旧转写挪进 run/<册>/before_redo_src/，
                                                            订正放到 guanglu3/text_fixes.json，接着跑 tr_run.py 就只翻这几页
三份文字：
  底稿    05_translation/guanglu3/pages.jsonl，GPT 一家认的广禄本，翻译就是照它翻的
  裁定稿  01_data_prep/guanglu_ocr/final/，几家认、再看图裁定的广禄本，和底稿同一张书页一个文件
  原档    03_ocr_outputs/book_r4、book_r3，从 1969 版原档图上认的，两轮；带着乾隆本对照出的档（不拿广禄本帮忙）
出 05_translation/run/src_check/（不进 git）：diffs.csv 每处差别一行；text_fixes.json 要重翻的页怎么订正；index.html 核对页。
判定：底稿错（原档图认的和裁定稿一样）、书上排错（两份都照书，原档图和乾隆本一起不同意，书上这个写法别处没有）、裁定稿错、写法、没法定。
只有前两种订正。旧译文当时就照对的词理解了的不重翻（看它写的切分，译文好坏不归这个脚本管）。
"""
import argparse
import csv
import html
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import final_text as T  # noqa: E402
import guanglu_gold as gg  # noqa: E402
import ql_align as A  # noqa: E402
import ql_fix as F  # noqa: E402
import tr_card as tc  # noqa: E402
import tr_run as tr  # noqa: E402
from book_ocr import load_results  # noqa: E402

ROOT = F.ROOT
G3 = ROOT / "05_translation/guanglu3/pages.jsonl"
OUT = ROOT / "05_translation/run/src_check"
DOUBT = re.compile(r"[〔〕?？·\\'’­​：:]")  # GPT 标拿不准的括号、断行的连字符这些，去掉再比
COMMON = 5  # 一个写法在别的 38 册里出现 5 次以上算常见（Claude 定）
BOOK = {"1": "huang", "2": "ze"}
HAN = re.compile(r"[一-鿿]")


def clean(w):
    return A.clean_word(DOUBT.sub("", w)).replace("ü", "ū").replace("а", "a").replace("ẹ", "e")


def toks(words):
    """[(原样的词, 第几个词)] → 去掉标点记号的词，涂掉的字 kind=del。at 是它在页里第几个原样的词。"""
    out = []
    for t in A.face_tokens([(DOUBT.sub("", w), at, 0) for w, at in words]):
        w = clean(t["w"])
        if t["kind"] != "unc" and w and not HAN.search(w):
            out.append({"w": w, "kind": t["kind"], "at": t["bp"]})
    return out


def g3_tokens(p):
    """at 数的是 tr_run.is_word 认的词，和那边打订正的数法一样；别的记号 at 是 -1。"""
    out, at = [], 0
    for ln in p["lines"]:
        for w in ln:
            if tr.is_word(w):
                out += [(x, at) for x in (w["m"] + w["p"] if "m" in w else w["mark"]).split()]
                at += 1
            elif "mark" in w:
                out.append((w["mark"], -1))
    return toks(out)


def final_tokens():
    """{书页: (词, 原样的词)}，at 是在原样的词里第几个。"""
    out = {}
    for v in (1, 2):
        for bp, lines in gg.load_pages(A.G_DIR / "final", v):
            raw = [w for ln in lines for w in ln if not gg.is_folio(w) and not gg.NOTE.fullmatch(w)]
            out[f"v{v}_p{bp + gg.OFFSET[v]:03d}"] = (toks([(w, n) for n, w in enumerate(raw)]), raw)
    return out


def evidence(jobs):
    """{书页: [(广禄本的词, {原档认的词、档、说明、1969 页})]}，顺序照书。"""
    m, o = load_results(ROOT / "03_ocr_outputs/book_r4"), load_results(ROOT / "03_ocr_outputs/book_r3")
    faces = [f for f in A.load_faces() if f["page_1969"] and int(f["page_1969"]) in m]
    pages = [int(f["page_1969"]) for f in faces]
    res = T.run_all([(m[p]["text"], o[p]["text"], None) for p in pages], jobs)
    ev = defaultdict(list)
    for f, p, (text, spans, _) in zip(faces, pages, res):
        g = [t for t in f["toks"] if t["kind"] != "unc"]
        sp = [(clean(text[a:b]), t, why) for a, b, t, why in spans]
        sp = [s for s in sp if s[0]]
        back = {j: k for k, j in enumerate(F.pair([s[0] for s in sp], [t["w"] for t in g])) if j is not None}
        for j, t in enumerate(g):
            w, tier, why = sp[back[j]] if j in back else ("", "", "")
            ev[f"v{f['vol']}_p{t['bp'] + gg.OFFSET[f['vol']]:03d}"].append((clean(t["w"]), {"w": w, "tier": tier, "why": why, "page": p}))
    return ev


def attach(tokens, evs):
    """裁定稿的词和原档证据照原文对上（残缺补入的字没有证据）。"""
    for t in tokens:
        t["ev"] = None
    for a, b, n in SequenceMatcher(None, [t["w"] for t in tokens], [e[0] for e in evs], autojunk=False).get_matching_blocks():
        for k in range(n):
            tokens[a + k]["ev"] = evs[b + k][1]


def segments(a, b):
    """底稿 a、裁定稿 b 对齐，连着不一样的并成一段 → [([a 下标], [b 下标])]；另给一样的 [(i, j)]。"""
    pr = F.pair([t["w"] for t in a], [t["w"] for t in b])
    ops, j0 = [], 0
    for i, j in enumerate(pr):
        if j is not None:
            ops += [(None, k) for k in range(j0, j)]
            j0 = j + 1
        ops.append((i, j))
    ops += [(None, k) for k in range(j0, len(b))]
    segs, same, cur = [], [], None
    for i, j in ops:
        if i is not None and j is not None and a[i]["w"] == b[j]["w"]:
            same.append((i, j))
            cur = None
            continue
        if cur is None:
            cur = ([], [], same[-1][0] if same else -1)
            segs.append(cur)
        if i is not None:
            cur[0].append(i)
        if j is not None:
            cur[1].append(j)
    return segs, same


def judge(ga, gb, ev, voc, page_words, book=Counter()):
    """一段差别谁对 → (底稿错 / 裁定稿错 / 写法 / 没法定, 依据)。ga、gb 是两边的词，ev 是裁定稿每个词在原档上认的。"""
    hit = sum(e == g for e, g in zip(ev, gb))
    if gb and hit >= .6 * len(gb):
        return "底稿错", "原档图认的和裁定稿一样"
    if not gb:
        ok = sum(w in page_words for w in ga) >= .6 * len(ga)
        return ("裁定稿错", "这几个词原档图上有") if ok else ("没法定", "")
    if not ga:
        return "裁定稿错", "多出来的词原档图上没有"
    if any(e in ga for e in ev if e):
        return "裁定稿错", "原档图认的和底稿一样"
    if "".join(ga) == "".join(gb):
        glued = all(voc[w] >= COMMON for w in ga) or (not any(voc[w] for w in gb) and any(voc[w] >= COMMON for w in ga))
        return ("裁定稿错", "裁定稿把两个词粘在一起") if glued else ("底稿错", "底稿把一个词断开了")
    if len(ga) == len(gb) and all(A.minor_eq(x, y) for x, y in zip(ga, gb)):
        return "写法", "只差圈点"
    if all(voc[w] + book[w] >= COMMON for w in gb) and not all(voc[w] for w in ga):
        return "底稿错", "底稿这个写法别处没有，裁定稿的常见"
    return "没法定", ""


def misprint(w, e, voc, book, around):
    """两份广禄本都认成 w、原档图和乾隆本都是 e，还要：w 在别的 38 册里没有、这两册里只有这一处，e 常见，只差一两个字母。
    w 只是比 e 多个词尾或少个词尾的（giyabani / giyaban）是乾隆本改的，不算；e 和旁边的词一样的是对齐错了一格，也不算。"""
    if not e or e["w"] == w or e["tier"] != "A" or e["why"] or " " in e["w"] or e["w"] in around:
        return False
    stem = re.sub(r"(ni|i|be|de|ci)$", "", w)
    return bool(voc[w] == 0 and book[w] == 1 and voc[e["w"]] >= COMMON and A.lev(w, e["w"]) <= 2
                and not w.startswith(e["w"]) and not e["w"].startswith(w) and not (stem != w and (voc[stem] or book[stem])))


def read_right(old, new, cands):
    """旧译文有没有照对的词去理解：它写的切分拼回去，等于订正后的词，或等于卡里给这个词的某个切法。"""
    s = re.sub(r"[^a-zūšž]", "", (old or "").lower())
    return bool(s) and any(s == x or A.minor_eq(s, x) for x in {new, *(c["split"].replace("-", "") for c in cands)})


def vocab():
    """别的 38 册定稿里，和乾隆本合的词各出现几次。"""
    voc = Counter()
    for f in sorted(T.OUT.glob("*.jsonl")):
        if not re.search("荒字|昃字", f.name):
            for r in map(json.loads, f.read_text(encoding="utf-8").splitlines()):
                voc.update(clean(r["text"][a:b]) for a, b, t, _ in r["spans"] if t == "A")
    return voc


def old_splits(key):
    """旧译文每个词的 (词, 切分)。"""
    f = ROOT / f"05_translation/run/{BOOK[key[1]]}/out/{key}.json"
    return [(clean(str(g.get("tok", ""))), str(g.get("split") or "")) for g in json.loads(f.read_text(encoding="utf-8"))["gloss"]] if f.exists() else None


CSS = """<style>body{font:14px/1.7 "Microsoft YaHei",sans-serif;margin:0;background:#fbfaf7;color:#222}header,main{padding:14px 24px}
h1{font-size:20px;margin:0}section{display:grid;grid-template-columns:minmax(320px,46%) 1fr;gap:18px;padding:14px 24px;border-top:2px solid #e3e0d8}
section img{width:100%;border:1px solid #ddd}table{border-collapse:collapse;background:#fff}td,th{border:1px solid #e3e0d8;padding:5px 9px;text-align:left;vertical-align:top}
th{background:#f3f1ec}.l{font-family:Consolas,monospace;font-size:15px}.x{background:#fbd0cb}.y{background:#d7ecd9}.mut{color:#777}</style>"""


def table(rows, page=False):
    h = "".join(f"<th>{x}</th>" for x in (["书页"] if page else []) + ["原来翻译用的", "改成", "为什么", "旧译文", "前后几个词"])
    e = html.escape
    return f"<table><tr>{h}</tr>" + "".join(
        "<tr>" + (f"<td>第 {r['书页'][1]} 册第 {r['书第几页']} 页</td>" if page else "")
        + f"<td class='l x'>{e(r['底稿']) or '（漏了）'}</td><td class='l y'>{e(r['改成']) or '（没有）'}</td><td>{r['判定']}：{e(r['依据'])}</td>"
        + f"<td>{r['旧译文']}</td><td class='l mut'>{e(r['前后'])}</td></tr>" for r in rows) + "</table>"


def html_report(rows, redo):
    import pymupdf
    (OUT / "img").mkdir(exist_ok=True)
    for f in (OUT / "img").glob("*.png"):
        if f.stem not in redo:
            f.unlink()
    docs = {v: pymupdf.open(ROOT / "00_raw_sources" / n) for v, n in (("1", "广禄_第一册_荒字档.pdf"), ("2", "广禄_第二册_昃字档.pdf"))}
    fix = [r for r in rows if r["旧译文"]]
    H = [f'<!doctype html><html lang="zh"><meta charset="utf-8"><title>翻译底稿核对</title>{CSS}<header><h1>《荒字》《昃字》翻译底稿核对</h1>',
         f"<p>要订正 {len(fix)} 处，其中要重翻的 {len(redo)} 页排在前面：左边是广禄本原书页，右边是改的地方。"
         "“底稿错”的，绿格里的词应该和左边书上印的一样；“书上排错”的，书上印的是红格里那样，是照原档图和乾隆本改的。</p></header>"]
    for k in redo:
        f = OUT / "img" / f"{k}.png"
        if not f.exists():
            docs[k[1]][int(k[4:]) - 1].get_pixmap(dpi=110, colorspace=pymupdf.csGRAY).save(f)
        rs = [r for r in fix if r["书页"] == k]
        H.append(f"<section><img src='img/{k}.png' loading='lazy'><div><b>第 {k[1]} 册第 {rs[0]['书第几页']} 页</b>（{k}）{table(rs)}</div></section>")
    H += ["<main><h3>也要订正、但旧译文当时就读对了的（不重翻）</h3>", table([r for r in fix if r["书页"] not in redo], True),
          "<h3>原来翻译用的没错，是识别线那份转写错了（不用管译文）；或者定不了的</h3>",
          table([r for r in rows if not r["旧译文"]], True), "</main></html>"]
    (OUT / "index.html").write_text("\n".join(H), encoding="utf-8")


def apply(fixes, run=None, dst=None):
    """旧译文、卡、转写挪走（不删），订正放到 tr_run 读的地方。已经挪过的页不再挪，免得盖掉最早那份。
    复查的记录和改前备份也挪：留着的话 tr_recheck 会当这页查过了，还拿旧译文去比。"""
    run, dst = run or ROOT / "05_translation/run", dst or tr.FIXES
    if dst.exists():
        raise SystemExit(f"{dst} 已经有了：换过一回。要再换先看清楚两份差在哪")
    dst.write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    n = 0
    for k in fixes:
        d = run / BOOK[k[1]]
        for f in [d / "out" / f"{k}.json", d / "cards" / f"{k}.json", d / "cards" / f"{k}.md", d / "input" / f"{k}.txt", d / "input" / f"{k}.ctx.txt",
                  d / "before_recheck" / f"{k}.json", d / "before_fix" / f"{k}.json", run / "recheck" / f"{k}.json"]:
            to = d / "before_redo_src" / f.parent.name / f.name
            if f.exists() and not to.exists():
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(f, to)
                n += 1
    print(f"{len(fixes)} 页换上订正，挪走 {n} 个旧文件")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.apply:
        return apply(json.loads((OUT / "text_fixes.json").read_text(encoding="utf-8")))
    if tr.FIXES.exists():
        raise SystemExit(f"订正已经换上了（{tr.FIXES}），译文也照它重翻过，再比会把新译文当旧的判。清单看 {OUT}")
    fin, ev, voc, ix = final_tokens(), evidence(a.jobs), vocab(), tc.build_index()
    read = load_results(ROOT / "03_ocr_outputs/book_r4")
    mine = {p["key"] for b in tr.GUANGLU for p in tr.book_pages(b, fixed=False)}
    rows, fixes, n = [], defaultdict(list), Counter()
    pages = [json.loads(x) for x in G3.read_text(encoding="utf-8").splitlines()]
    book = Counter(t["w"] for p in pages for t in g3_tokens(p))
    seen = {p["key"]: {e["page"] for _, e in ev.get(p["key"], [])} for p in pages}
    for x, p in enumerate(pages):
        k = p["key"]
        if k not in mine:  # 第 1 册里夹的昃字叶，翻译用第 2 册的
            continue
        ta, (tb, raw) = g3_tokens(p), fin[k]
        attach(tb, ev.get(k, []))
        near = seen[k]
        if not near and 0 < x < len(pages) - 1:  # 这一页的原档面没配上：看前后两页之间的
            lo, hi = seen[pages[x - 1]["key"]], seen[pages[x + 1]["key"]]
            near = set(range(max(lo), min(hi) + 1)) if lo and hi and 0 <= min(hi) - max(lo) <= 8 else set()
        page_words = {w["w"] for q in {x + d for x in near for d in (-1, 0, 1)} if q in read for w in T.words_of(read[q]["text"])}
        segs, same = segments(ta, tb)
        todo = []  # (底稿下标, 前一个词, 新词, 新的原样写法, 判定, 依据, 原档认的)
        for ia, ib, prev in segs:
            e = [((tb[j]["ev"] or {}).get("w") or "") for j in ib]
            v, why = judge([ta[i]["w"] for i in ia], [tb[j]["w"] for j in ib], e, voc, page_words, book)
            todo.append((ia, prev, [tb[j]["w"] for j in ib], [raw[x] for x in dict.fromkeys(tb[j]["at"] for j in ib)], v, why, e))
        for i, j in same:
            if misprint(ta[i]["w"], tb[j]["ev"], voc, book, {t["w"] for t in ta[max(0, i - 2):i] + ta[i + 1:i + 3]}):
                e = tb[j]["ev"]["w"]
                todo.append(([i], i - 1, [e], [re.sub(re.escape(ta[i]["w"]), e, raw[tb[j]["at"]], flags=re.I)], "书上排错", "原档图和乾隆本一样，书上这个写法别处没有", [e]))
        g = old_splits(k) if any(t[4] in ("底稿错", "书上排错") for t in todo) else None
        where = {}
        if g:
            for x, y, m in SequenceMatcher(None, [t["w"] for t in ta], [t for t, _ in g], autojunk=False).get_matching_blocks():
                where.update({x + d: g[y + d][1] for d in range(m)})
        for ia, prev, new, newraw, v, why, e in sorted(todo, key=lambda t: t[0] or [t[1] + .5]):
            redo = ""
            if v in ("底稿错", "书上排错"):
                items, _ = ix.lookup(new)
                redo = int(not (len(ia) == len(new) and all(read_right(where.get(i), w, it["cands"]) for i, w, it in zip(ia, new, items))))
                at = sorted({ta[i]["at"] for i in ia if ta[i]["at"] >= 0})
                fixes[k].append({"at": at[0] if at else ta[prev]["at"] + 1 if prev >= 0 else 0, "n": at[-1] - at[0] + 1 if at else 0, "new": [w.replace("ü", "ū") for w in newraw], "redo": redo})
            c = ia[0] if ia else prev + 1
            rows.append({"书页": k, "书第几页": p["book_page"], "判定": v, "底稿": " ".join(ta[i]["w"] for i in ia), "改成": " ".join(new),
                         "旧译文": {"": "", 0: "读对了", 1: "没读对"}[redo], "依据": why, "原档认的": " ".join(x or "—" for x in e),
                         "1969页": " ".join(map(str, sorted(near))), "前后": " ".join(t["w"] for t in ta[max(0, c - 3):c + len(ia) + 3])})
            n[v] += 1
    redo = {k: v for k, v in fixes.items() if any(x["redo"] for x in v)}
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "diffs.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (OUT / "text_fixes.json").write_text(json.dumps(redo, ensure_ascii=False, indent=1), encoding="utf-8")
    html_report(rows, redo)
    print(f"{len(mine)} 页；" + "，".join(f"{k} {v} 处" for k, v in n.most_common()))
    print(f"底稿要订正的 {len(fixes)} 页，其中旧译文没读对、要重翻的 {len(redo)} 页：" + "，".join(sorted(redo)))


if __name__ == "__main__":
    main()
