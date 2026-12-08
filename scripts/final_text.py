"""定稿转写（v2_1.md 10.6，做法 Claude 定）：第四轮的稿当底，和第三轮的稿、乾隆本对着看，每个词标一个可信档。

用法：uv run python scripts/final_text.py eval [--jobs N]             验证集 70 面上量：错字率、每一档对多少
      uv run python scripts/final_text.py build [--jobs N]            全书出定稿，一册一个 jsonl，加 index.html 和每册核对页
      （默认拿 03_ocr_outputs/book_r4 当底，book_r3 当对照；--main、--other 改）
出到 04_diff_and_qa/verified_translit/（不进 git）。

每个词的档：
  S 和广禄本一样（只有荒字、昃字）
  A 和乾隆本一样，或照乾隆本改过的（只差圈点、只差一两个字母）
  B 和乾隆本不一样，但两轮的稿认得一样：多半是原档真和乾隆本不同
  C 这一页乾隆本里找不到，两轮的稿认得一样
  U 拿不准：两轮的稿不一样，乾隆本也帮不上
涂掉的字：两轮都有的照档；只有第三轮标了涂改的，补进来，一律记 U（第四轮漏标涂改）。旁补的字不补：验证集上补了没变好。
两轮都没有、乾隆本有的字不补：分不清是漏认还是乾隆本加的。第三轮和乾隆本都有、第四轮漏了的补上，记 A。
"""
import argparse
import csv
import html
import json
import random
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_grade as G  # noqa: E402
import ql_align as A  # noqa: E402
import ql_fix as F  # noqa: E402
import val_score as V  # noqa: E402
from book_ocr import load_results  # noqa: E402

ROOT = F.ROOT
OUT = ROOT / "04_diff_and_qa/verified_translit"
TIERS = "SABCU"
BROKEN_U = 0.5  # 一页里 U 占到一半，整页当没认出来（Claude 定）


def words_of(text):
    return [t for t in G.ocr_tokens(text) if t["kind"] != "unc"]


def del_groups(toks):
    out, prev = [], None
    for i, t in enumerate(toks):
        if t["kind"] == "del":
            if prev == (t["grp"], i - 1):
                out[-1].append(i)
            else:
                out.append([i])
            prev = (t["grp"], i)
    return out


def finalize(main, other, cmp, forms, vocab, gold=None):
    """→ (定稿, [[起, 止, 档, 说明], …])。main 底稿，other 对照稿，cmp 是 ql_fix.compare(main)，gold 是广禄本标签。"""
    seq, ops, _ = cmp
    ta, tb = words_of(main), words_of(other)
    at = {t["at"]: i for i, t in enumerate(ta)}
    ab = F.pair([t["w"] for t in tb], [t["w"] for t in ta])  # 对照稿每个词 → 底稿下标
    same = {a: tb[b]["w"] for b, a in enumerate(ab) if a is not None}
    word, tier, why = [main[slice(*t["at"])] for t in ta], ["U"] * len(ta), [""] * len(ta)

    _, dec = F.fix_page(main, cmp, forms, vocab)
    for i, c, old, new, q, op in dec:
        k = at[seq[i]["at"]]
        agree = same.get(k) == old
        if c == "ok":
            tier[k] = "A"
        elif c == "fix":
            word[k], tier[k], why[k] = new, "A", f"照乾隆本改，原认 {old}"
        elif op == "minor" and " " not in q:
            word[k], tier[k], why[k] = F.old_forms(q, forms)[0], "A", f"只差圈点，照乾隆本定，原认 {old}"
        elif agree:
            tier[k], why[k] = ("B", f"乾隆本 {q or '没有'}") if ops else ("C", "")
        elif k in same and q and same[k] in F.old_forms(q, forms):
            word[k], tier[k], why[k] = same[k], "A", f"用第三轮的（和乾隆本合），原认 {old}"
        else:
            why[k] = f"第三轮 {same.get(k, '没有')}" + (f"，乾隆本 {q}" if q else "")
    for k, t in enumerate(ta):
        if t["kind"] == "del":
            ok = same.get(k) == t["w"]
            tier[k], why[k] = ("B" if ops else "C") if ok else "U", "涂掉的字" + ("" if ok else f"，第三轮 {same.get(k, '没有')}")

    pre, post = {}, {}
    near = lambda b: 0 <= b < len(tb) and ab[b] is not None and ta[ab[b]]["w"] == tb[b]["w"]
    done = set()
    for g in del_groups(tb):
        m = [ab[b] for b in g]
        have = [a for a in m if a is not None]
        if any(ta[a]["kind"] == "del" for a in have):
            continue
        txt = " ".join(tb[b]["w"] for b in g)
        lo, hi = g[0] - 1, g[-1] + 1
        if len(have) == len(g) and have[-1] - have[0] == len(g) - 1 and all(ta[a]["w"] == tb[b]["w"] for a, b in zip(m, g)):
            pre[have[0]], post[have[-1]] = "[DEL: ", [("]", None)]
            for a in have:
                tier[a], why[a] = "U", "只有第三轮标了涂掉"
        elif not have and near(lo) and near(hi) and ab[hi] == ab[lo] + 1:
            post.setdefault(ab[lo], []).extend([(" [DEL: ", None), (txt, ("U", "只有第三轮有这处涂掉的字")), ("]", None)])
        done.update(g)

    # 乾隆本有、底稿没有的词：第三轮也有才补
    k = None
    for op, gi, q in ops:
        if gi:
            k = at.get(seq[gi[-1]].get("at"))
        elif op == "q_only" and k is not None:
            b = next((b for b, a in enumerate(ab) if a == k), None)
            while b is not None and b + 1 < len(tb) and ab[b + 1] is None and tb[b + 1]["kind"] == "word" and b + 1 not in done:
                b += 1
                if any(tb[b]["w"] in F.old_forms(x, forms) for x in q):
                    post.setdefault(k, []).extend([(" ", None), (tb[b]["w"], ("A", "第四轮漏了，第三轮和乾隆本都有"))])
                    done.add(b)
                    break

    if gold is not None:
        gt = [t["w"] for t in words_of(gold)]
        clean = [A.clean_word(w) for w in word]
        for k, g in enumerate(F.pair(clean, gt)):
            if g is not None and gt[g] == clean[k]:
                tier[k], why[k] = "S", ""
            else:
                tier[k], why[k] = "U", (f"广禄本 {gt[g]}" if g is not None else "广禄本没有") + (f"；{why[k]}" if why[k] else "")

    out, cur, spans = "", 0, []

    def put(w, info):
        nonlocal out
        if info:
            spans.append([len(out), len(out) + len(w), *info])
        out += w

    for k, t in enumerate(ta):
        a, b = t["at"]
        put(main[cur:a] + pre.get(k, ""), None)
        put(word[k], (tier[k], why[k]))
        for w, info in post.get(k, []):
            put(w, info)
        cur = b
    return out + main[cur:], spans


_X = {}


def _init(forms, vocab):
    F._init()
    _X.update(forms=forms, vocab=vocab)


def _work(job):
    main, other, gold = job
    cmp = F.compare(main)
    return (*finalize(main, other, cmp, _X["forms"], _X["vocab"], gold), cmp[2])


def run_all(jobs_list, jobs):
    train = F.load("train.jsonl")
    forms, vocab = F.build_forms(F.compare_all([r["label"] for r in train], jobs))
    with ProcessPoolExecutor(jobs, initializer=_init, initargs=(forms, vocab)) as ex:
        return list(ex.map(_work, jobs_list, chunksize=4))


def evaluate(jobs):
    val = F.load("val.jsonl")
    rd = lambda d: [(ROOT / "03_ocr_outputs/val_bench" / d / f"{r['id']}.txt").read_text(encoding="utf-8") for r in val]
    main, other = rd("r4_2_q8"), rd("r3_s2b_400_q8")
    res = run_all([(a, b, None) for a, b in zip(main, other)], jobs)
    for name, idx in (("70 面", range(70)), ("单号 35 面", range(0, 70, 2)), ("双号 35 面", range(1, 70, 2))):
        n, s0, s1, ph = Counter(), [], [], Counter()
        for i in idx:
            g = val[i]["label"]
            s0.append(V.score_page(g, main[i]))
            s1.append(V.score_page(g, res[i][0]))
            gt = [t["w"] for t in words_of(g)]
            hw = [A.clean_word(res[i][0][a:b]) for a, b, *_ in res[i][1]]
            for (a, b, t, _), m, w in zip(res[i][1], F.pair(hw, gt), hw):
                for x in w.split() or [w]:
                    n.update({(t, "总"): 1, (t, "对"): m is not None and gt[m] == w})
        cer = lambda s: sum(x["dist"] for x in s) / sum(x["chars"] for x in s)
        for s, k in ((s0, "前"), (s1, "后")):
            for x in s:
                ph.update({k + "对上": x["ph_match"].get("DEL:", 0), k + "标了": x["ph_hyp"].get("DEL:", 0),
                           k + "答案": x["ph_gold"].get("DEL:", 0)})
        N = sum(v for (t, k), v in n.items() if k == "总")
        print(f"{name}：错字率 第四轮原稿 {cer(s0):.2%} → 定稿 {cer(s1):.2%}；涂掉的字 答案 {ph['前答案']} 处，"
              f"对上 {ph['前对上']}→{ph['后对上']}，标了 {ph['前标了']}→{ph['后标了']}")
        print("  " + "，".join(f"{t} {n[t, '总']} 词（{n[t, '总'] / N:.1%}）对 {n[t, '对'] / n[t, '总']:.1%}" for t in TIERS if n[t, "总"]))


CSS = """<style>body{font:14px/1.6 "Microsoft YaHei",sans-serif;margin:0;background:#fbfaf7;color:#222}
header,main{padding:14px 24px}h1{font-size:20px;margin:0 0 6px}table{border-collapse:collapse;background:#fff}
th,td{border:1px solid #e3e0d8;padding:5px 9px;text-align:right}th{background:#f3f1ec}td.l,th.l{text-align:left}
.S{background:#d7ecd9}.B{background:#fff0c2}.C{background:#dbe8f7}.U{background:#fbd0cb}
section{display:grid;grid-template-columns:minmax(300px,42%) 1fr;gap:18px;padding:14px 24px;border-top:2px solid #e3e0d8}
section img{width:100%}.t{font:16px/2.1 Consolas,monospace;background:#fff;border:1px solid #e3e0d8;padding:8px 14px;position:sticky;top:0}
.t span[title]{cursor:help;border-radius:3px}.mut{color:#6b6b6b}</style>"""
KEY = ("<p>不上色的是 A：和乾隆本合。<span class='S'>绿</span>和广禄本一样；<span class='B'>黄</span>和乾隆本不同、两遍认得一样；"
       "<span class='C'>蓝</span>乾隆本里没有、两遍认得一样；<span class='U'>红</span>拿不准。鼠标停在词上看原因。</p>")


def paint(text, spans):
    out, cur = [], 0
    for a, b, t, why in spans:
        out.append(html.escape(text[cur:a]))
        w, tip = html.escape(text[a:b]), html.escape(why, quote=True)
        out.append(f'<span class="{t}" title="{tip}">{w}</span>' if t != "A" or why else w)
        cur = b
    return "".join(out) + html.escape(text[cur:])


def build(main_dir, other_dir, jobs):
    main, other = load_results(main_dir), load_results(other_dir)
    pages = sorted(set(main) & set(other))
    lost = sorted(set(main) ^ set(other))
    gold = {r["page_1969"]: r["label"] for n in ("train.jsonl", "val.jsonl") for r in F.load(n)}
    res = run_all([(main[p]["text"], other[p]["text"], gold.get(p)) for p in pages], jobs)
    OUT.mkdir(parents=True, exist_ok=True)
    for f in [*OUT.glob("*.jsonl"), *OUT.glob("ce_*.html")]:
        f.unlink()
    by = {}
    for p, (text, spans, grade) in zip(pages, res):
        m = main[p]
        n = Counter(s[2] for s in spans)
        bad = m.get("finish") == "length" or not spans or n["U"] >= BROKEN_U * len(spans)
        by.setdefault(m["ce"], []).append({"page": p, "ce": m["ce"], "vol": m["vol"], "image": m["image"], "ql_grade": grade, "unread": bad,
                                           "n": {t: n[t] for t in TIERS if n[t]}, "text": text, "spans": spans})
    rows, tot = [], Counter()
    for k, (ce, rs) in enumerate(by.items(), 1):
        (OUT / f"{k:02d}_{ce}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs), encoding="utf-8", newline="\n")
        n = Counter()
        for r in rs:
            if not r["unread"]:
                n.update(r["n"])
        row = {"原档": ce, "页数": len(rs), "没认出来的页": sum(r["unread"] for r in rs), "词数": sum(n.values()), **{t: n[t] for t in TIERS}}
        rows.append(row)
        tot.update({a: b for a, b in row.items() if a != "原档"})
        ok = [r for r in rs if not r["unread"]]
        pick = sorted(random.Random(ce).sample(ok, min(5, len(ok))), key=lambda r: r["page"])
        H = [f'<!doctype html><html lang="zh"><meta charset="utf-8"><title>{ce}核对页</title>', CSS,
             f"<header><h1><a href='index.html'>全书</a> › {ce}，随机 5 面</h1>{KEY}</header>"]
        for r in pick:
            img = "../../01_data_prep/" + r["image"]
            c = "，".join(f"{t} {v}" for t, v in r["n"].items())
            H.append(f"<section><img src='{img}' loading='lazy'><div><b>第 {r['page']} 页</b> <span class='mut'>{c}</span>"
                     f"<div class='t'>{paint(r['text'], r['spans'])}</div></div></section>")
        (OUT / f"ce_{k:02d}.html").write_text("\n".join(H) + "</html>", encoding="utf-8")
    cell = lambda r, t: f"<td class='{t}'>{r[t] / max(1, r['词数']):.0%}</td>"
    H = ['<!doctype html><html lang="zh"><meta charset="utf-8"><title>全书定稿转写</title>', CSS,
         f"<header><h1>全书定稿转写</h1>{KEY}</header><main><table><tr><th class='l'>原档</th><th>页数</th><th>没认出来的页</th><th>词数（不算没认出来的页）</th>",
         "".join(f"<th>{t}</th>" for t in TIERS) + "</tr>"]
    for k, r in enumerate(rows + [{"原档": "合计", **tot}], 1):
        name = f"<a href='ce_{k:02d}.html'>{r['原档']}</a>" if k <= len(rows) else "<b>合计</b>"
        H.append(f"<tr><td class='l'>{name}</td><td>{r['页数']}</td><td>{r['没认出来的页']}</td><td>{r['词数']}</td>"
                 + "".join(cell(r, t) for t in TIERS) + "</tr>")
    (OUT / "index.html").write_text("\n".join(H) + "</table></main></html>", encoding="utf-8")
    with open(OUT / "每册档次.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(pages)} 页、{len(by)} 册；只有一遍的页 {len(lost)}（没进定稿）；没认出来的页 {tot['没认出来的页']}")
    print(f"共 {tot['词数']} 词：" + "，".join(f"{t} {tot[t]}（{tot[t] / tot['词数']:.1%}）" for t in TIERS) + f"\n→ {OUT / 'index.html'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["eval", "build"])
    ap.add_argument("--main", type=Path, default=ROOT / "03_ocr_outputs/book_r4")
    ap.add_argument("--other", type=Path, default=ROOT / "03_ocr_outputs/book_r3")
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    evaluate(a.jobs) if a.mode == "eval" else build(a.main, a.other, a.jobs)
