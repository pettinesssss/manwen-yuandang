"""广禄本两册的复查（translation_flow.md 5.7）。

用法：
  python scripts/tr_recheck.py --rank-only
  python scripts/tr_recheck.py [--pages v2_p240,...] [--workers 3]
"""
import argparse
import csv
import difflib
import json
import math
import os
import random
import re
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_card as tc  # noqa: E402
import tr_check as tk  # noqa: E402
import tr_exam_run as tr  # noqa: E402
import tr_run as trn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "05_translation" / "run"
RECHECK_MODEL = "gemini-4-neon-high"
STOP = set("的了之把而於于在與与以也是所者其被將将使")
NON_WORD = re.compile(r"[\s\W_]")


def load_g3_pages(g3_file=trn.G3 / "pages.jsonl"):
    """读广禄本 pages.jsonl（同页以最后一行为准），返回 [(book, page_dict), ...]。"""
    by_key = {}
    for ln in Path(g3_file).read_text(encoding="utf-8").splitlines():
        if ln.strip():
            p = json.loads(ln)
            by_key[p["key"]] = p
    out = []
    for book in ("huang", "ze"):
        for bp in trn.book_pages(book):
            out.append((book, by_key[bp["key"]]))
    return out


def clean_m(m):
    """去掉广禄本词上附带的书上记号，与定稿 tok 口径对齐。"""
    return "".join(tc.WORD.findall(tc.norm(str(m))))


def align_words(gloss, words):
    """对齐定稿 gloss 与广禄本带 m 的词，返回 [(gloss_idx, words_idx), ...]。"""
    toks = [tc.norm(str(g.get("tok", ""))) for g in gloss]
    ms = [clean_m(w.get("m", "")) for w in words]
    if toks == ms:
        return [(i, i) for i in range(len(toks))]
    sm = difflib.SequenceMatcher(None, toks, ms, autojunk=False)
    return [(blk.a + k, blk.b + k) for blk in sm.get_matching_blocks() for k in range(blk.size)]


def clean_zh(s):
    """去掉虚词与非汉字，返回余下的汉字集合。"""
    return {c for c in str(s) if "\u4e00" <= c <= "\u9fff" and c not in STOP}


def is_diff(zh, z):
    """去掉虚词后判定两份汉义是否不一样；任一侧为空返回 None（不计入比过）。"""
    a, b = clean_zh(zh), clean_zh(z)
    if not a or not b:
        return None
    return not bool(a & b)


def _write_atomic(path, text):
    """先写同目录临时文件再原子替换，避免中断留下半截文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_tr_for_rank(book_dir, key):
    """读复查前的原稿：已有 before_recheck 备份则优先读旧定稿，否则读 out/。"""
    before = book_dir / "before_recheck" / f"{key}.json"
    p = before if before.exists() else book_dir / "out" / f"{key}.json"
    return json.loads(p.read_text(encoding="utf-8"))


def score_page(book, g3_page, tr_doc):
    """算一页的差异分及不一样的词清单。"""
    words = [w for ln in g3_page["lines"] for w in ln if "m" in w]
    gloss = tr_doc.get("gloss", [])
    pairs = align_words(gloss, words)
    name_is = {n["i"] for n in tr_doc.get("names", []) if isinstance(n, dict) and "i" in n}
    compared = diff = name_diff = 0
    diffs = []
    for i, j in pairs:
        zh = str(gloss[i].get("zh", "")).strip()
        z = str(words[j].get("z", "")).strip()
        d = is_diff(zh, z)
        if d is None:
            continue
        compared += 1
        if d:
            diff += 1
            word_i = gloss[i].get("i", i)
            if word_i in name_is:
                name_diff += 1
            diffs.append({"i": word_i, "tok": gloss[i].get("tok", ""), "ours": zh, "old": z})
    score = diff / compared if compared else 0.0
    return {"page": g3_page["key"], "book": book, "compared": compared, "diff": diff,
            "name_diff": name_diff, "score": score, "diffs": diffs}


def rank_pages(items):
    """两册合在一起从高到低排，前 10%（向上取整）及线上同分的页标 selected=True。"""
    rows = sorted(items, key=lambda r: (-r["score"], r["page"]))
    if not rows:
        return rows
    cutoff = rows[math.ceil(len(rows) * 0.1) - 1]["score"]
    for r in rows:
        r["selected"] = r["score"] >= cutoff
    return rows


def write_rank_csv(rows, path):
    """写 rank.csv。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["page", "book", "compared", "diff", "name_diff", "score", "selected"])
        for r in rows:
            w.writerow([r["page"], r["book"], r["compared"], r["diff"], r["name_diff"],
                        f"{r['score']:.4f}", int(r["selected"])])


def shuffle_choices(key, diffs):
    """按页号做种子把定稿/旧译随机排成甲、乙。"""
    rnd = random.Random(key)
    out = []
    for it in diffs:
        order = ["ours", "old"]
        rnd.shuffle(order)
        out.append({"i": it["i"], "tok": it["tok"], "ours": it["ours"], "old": it["old"],
                    "who": {"甲": order[0], "乙": order[1]}, "甲": it[order[0]], "乙": it[order[1]]})
    return out


def build_recheck_prompt(d, key, old_tr, choices, old_zh):
    """在 tr_run.build_prompt 全文后接复查一节。"""
    base = trn.build_prompt(d, key)
    lines = [f"* 第 {c['i'] + 1} 词（i={c['i']}） {c['tok']}：甲「{c['甲']}」 ／ 乙「{c['乙']}」" for c in choices]
    diff_block = "\n".join(lines) or "（无）"
    sec = [
        "",
        "## 复查",
        "",
        "### 这一页现在的定稿 JSON",
        "",
        json.dumps(old_tr, ensure_ascii=False, indent=1),
        "",
        "### 两种译法不一样的词",
        "",
        diff_block,
        "",
        "### 另一份旧译（只用来参考意思，不许照抄它的字句）",
        "",
        old_zh,
        "",
        "### 复查要求",
        "",
        "* 请照上面给的查词卡逐条判断清单里的词；定稿哪里错了就改（逐词 gloss 和白话 baihua 同步改，仍用正体字并守文风和红线词规定）。",
        "* 两种译法只是文白不同、用字不同、详略不同而意思一样的，一律选\"都可\"；只有意思真不一样（词义、谁对谁做、时态、否定、数目、专名指的是谁）才选甲或乙。不要因为\"偏文言\"或\"更口语\"选一边。改白话照原翻译交代的文风要求，旧译只看意思。",
        "* 交回整页 JSON（格式和原来一样），另加一个字段 `\"recheck\"`：`[{\"i\": 词号, \"choice\": \"甲\"|\"乙\"|\"都可\"|\"都不对\", \"why\": \"一句话\"}]`，清单里每条都要有；`i` 填上面括号里的词号。",
        "* 没什么要改就原样交回定稿加 `\"recheck\"`。只输出这一个 JSON 对象，不要别的文字，不要 ``` 代码块。",
    ]
    return base + "\n".join(sec)


def ask_recheck(d, key, prompt, stop):
    """调 RECHECK_MODEL 复查，照抄 tr_run.ask 的做法。"""
    if stop.is_set():
        return None
    step = "recheck"
    js, meta, t0 = None, {}, time.time()
    for n in (1, 2):  # 交回的不是 JSON 再要一次
        if stop.is_set():
            break
        with tempfile.TemporaryDirectory() as td:
            try:
                text, meta = tr.call_agy(RECHECK_MODEL, prompt, Path(td))
            except Exception as e:  # noqa: BLE001  超时等：记下来，重跑补
                text, meta = "", {"note": f"{type(e).__name__}: {e}"[:200]}
        (d / "raw").mkdir(parents=True, exist_ok=True)
        (d / "raw" / f"{key}.{step}{n}.txt").write_text(text, encoding="utf-8")
        if meta.get("note") == "429":
            stop.set()
            js = None
            break
        js = tr.extract_json(text)
        if js is not None:
            break
    with trn.lock:
        f = d / "runlog.csv"
        new = not f.exists()
        with open(f, "a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["page", "step", "status", "secs", "note", "time"])
            w.writerow([key, step, "ok" if js is not None else "fail", int(time.time() - t0), meta.get("note", ""),
                        time.strftime("%Y-%m-%d %H:%M:%S")])
    return js


def copied_span(new_bh, old_zh, old_bh, min_len=8):
    """检查新白话与旧汉译（先统一正体、去标点和空白）是否有旧白话里没有的连续 min_len 字以上相同片段。"""
    nb = NON_WORD.sub("", tk.S2T.convert(str(new_bh)))
    oz = NON_WORD.sub("", tk.S2T.convert(str(old_zh)))
    ob = NON_WORD.sub("", tk.S2T.convert(str(old_bh)))
    best = ""
    for i in range(len(nb)):
        for k in range(len(best) + 1, len(nb) - i + 1):
            sub = nb[i:i + k]
            if sub not in oz:
                break
            if sub not in ob:
                best = sub
    return best if len(best) >= min_len else ""


def decide_accept(card, old_tr, new_tr, old_zh, glossary, names):
    """按自动检查不过条数与照抄规则判定收不收。"""
    old_rep = tk.check(card, old_tr, glossary, names)
    new_rep = tk.check(card, new_tr, glossary, names)
    old_fails = sum(p["fail"] for p in old_rep["problems"])
    new_fails = sum(p["fail"] for p in new_rep["problems"])
    copied = copied_span(new_tr.get("baihua", ""), old_zh, old_tr.get("baihua", ""))
    reasons = []
    if new_fails > old_fails:
        reasons.append(f"自动检查不过条数变多（旧 {old_fails} → 新 {new_fails}）")
    if copied:
        reasons.append(f"新白话照抄旧汉译（连续 {len(copied)} 字相同：「{copied}」）")
    return not reasons, "；".join(reasons), old_rep, new_rep, old_fails, new_fails, copied


def _prev_page_meta(pages_jsonl, key, default_fails):
    retried, first_fails = False, default_fails
    if pages_jsonl.exists():
        for ln in pages_jsonl.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                x = json.loads(ln)
                if x.get("key") == key:
                    retried = x.get("retried", False)
                    first_fails = x.get("first_fails", default_fails)
    return retried, first_fails


def recheck_page(row, g3_page, stop, run_dir=RUN, glossary=None, names=None):
    """对单页执行模型复查、收否判定与落盘。"""
    key, book = row["page"], row["book"]
    rec_dir = run_dir / "recheck"
    rec_file = rec_dir / f"{key}.json"
    if rec_file.exists() or stop.is_set():
        return
    d = run_dir / book
    with trn.page_lock(d, key) as mine:
        if not mine:
            print(f"{key} 别的一路正在复查，跳过", flush=True)
            return
        if rec_file.exists() or stop.is_set():
            return
        old_tr = load_tr_for_rank(d, key)
        card = json.loads((d / "cards" / f"{key}.json").read_text(encoding="utf-8"))
        choices = shuffle_choices(key, row["diffs"])
        prompt = build_recheck_prompt(d, key, old_tr, choices, g3_page["zh"])
        new_tr = ask_recheck(d, key, prompt, stop)
        if new_tr is None:
            print(f"{key} 没交回", flush=True)
            return
        accepted, reason, _, new_rep, old_fails, new_fails, copied = decide_accept(
            card, old_tr, new_tr, g3_page["zh"], glossary, names
        )
        recheck_list = new_tr.get("recheck", []) if isinstance(new_tr.get("recheck"), list) else []
        by_i = {c["i"]: c for c in choices}
        counts = {"甲": 0, "乙": 0, "都可": 0, "都不对": 0}
        source_counts = {"定稿": 0, "旧译": 0, "都可": 0, "都不对": 0}
        picked_old = []
        seen_i = set()
        recheck_skipped = 0
        for it in recheck_list:
            if not isinstance(it, dict):
                recheck_skipped += 1
                continue
            idx = it.get("i")
            if isinstance(idx, bool) or not isinstance(idx, int) or idx not in by_i or idx in seen_i:
                recheck_skipped += 1
                continue
            seen_i.add(idx)
            ch = str(it.get("choice", "")).strip()
            if ch not in counts:
                recheck_skipped += 1
                continue
            counts[ch] += 1
            if ch in ("都可", "都不对"):
                source_counts[ch] += 1
            else:
                c = by_i[idx]
                if c["who"][ch] == "ours":
                    source_counts["定稿"] += 1
                else:
                    source_counts["旧译"] += 1
                    picked_old.append({"i": c["i"], "tok": c["tok"], "ours": c["ours"],
                                       "old": c["old"], "why": str(it.get("why", ""))})
        if accepted:
            before_file = d / "before_recheck" / f"{key}.json"
            if not before_file.exists():
                _write_atomic(before_file, (d / "out" / f"{key}.json").read_text(encoding="utf-8"))
            clean_new = {k: v for k, v in new_tr.items() if k != "recheck"}
            _write_atomic(d / "out" / f"{key}.json", json.dumps(clean_new, ensure_ascii=False, indent=1))
            with trn.lock:
                pjl = d / "pages.jsonl"
                retried, first_fails = _prev_page_meta(pjl, key, old_fails)
                with open(pjl, "a", encoding="utf-8") as f:
                    f.write(json.dumps({
                        "key": key, "pass": new_rep["pass"], "retried": retried, "first_fails": first_fails,
                        "problems": new_rep["problems"], "wenyan": new_rep["wenyan_per100"], "recheck": True,
                    }, ensure_ascii=False) + "\n")
        _write_atomic(rec_file, json.dumps({
            "page": key, "book": book, "accepted": accepted, "reject_reason": reason,
            "old_fails": old_fails, "new_fails": new_fails, "copied": copied,
            "counts": counts, "source_counts": source_counts, "picked_old": picked_old,
            "recheck_skipped": recheck_skipped,
            "recheck": recheck_list,
        }, ensure_ascii=False, indent=1))
        print(f"{key} {'收' if accepted else '不收（' + reason + '）'} "
              f"旧不过 {old_fails} / 新不过 {new_fails}，甲 {counts['甲']} 乙 {counts['乙']}", flush=True)


def write_report(rec_dir=RUN / "recheck"):
    """汇总 run/recheck/*.json 写 run/recheck/report.md。"""
    rec_dir = Path(rec_dir)
    items = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(rec_dir.glob("*.json"))]
    acc = sum(1 for x in items if x["accepted"])
    rej = [x for x in items if not x["accepted"]]
    tot_src = {k: sum(x["source_counts"][k] for x in items) for k in ("定稿", "旧译", "都可", "都不对")}
    tot_lbl = {k: sum(x["counts"][k] for x in items) for k in ("甲", "乙", "都可", "都不对")}
    L = [
        "# 广禄本两册复查报告",
        "",
        f"* 已复查 {len(items)} 页：收了 {acc} 页，没收 {len(rej)} 页",
        f"* 各选项（按实际来源）：定稿 {tot_src['定稿']}、旧译 {tot_src['旧译']}、都可 {tot_src['都可']}、都不对 {tot_src['都不对']}"
        f"（按标签：甲 {tot_lbl['甲']}、乙 {tot_lbl['乙']}）",
        "",
        "## 没收的页",
        "",
    ]
    L += [f"* {x['page']}（{x['book']}）：{x['reject_reason']}" for x in rej] or ["* 无。"]
    L += ["", "## 选旧译的词", ""]
    old_rows = [(x["page"], x["accepted"], w) for x in items for w in x["picked_old"]]
    L += [
        f"* {pg}（{'收' if ok else '未收'}）第 {w['i'] + 1} 词 `i={w['i']}` {w['tok']}：定稿「{w['ours']}」 → 旧译「{w['old']}」"
        + (f"（{w['why']}）" if w.get("why") else "")
        for pg, ok, w in old_rows
    ] or ["* 无。"]
    (rec_dir / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rank-only", action="store_true")
    ap.add_argument("--pages", default="")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    g3_list = load_g3_pages()
    g3_map = {p["key"]: p for _, p in g3_list}
    scored = [score_page(book, p, load_tr_for_rank(RUN / book, p["key"])) for book, p in g3_list]
    ranked = rank_pages(scored)
    rec_dir = RUN / "recheck"
    write_rank_csv(ranked, rec_dir / "rank.csv")
    sel = [r for r in ranked if r["selected"]]
    print(f"共 {len(ranked)} 页，进复查 {len(sel)} 页（荒字 {sum(r['book'] == 'huang' for r in sel)}，"
          f"昃字 {sum(r['book'] == 'ze' for r in sel)}），线 {sel[-1]['score']:.4f}")
    if a.rank_only:
        return
    want = set(a.pages.split(",")) if a.pages else None
    todo = [r for r in ranked if (r["page"] in want if want is not None else r["selected"])]
    names = tk.load_json(tk.GLOSSARY / "names.json", {})
    stop = threading.Event()
    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(lambda r: recheck_page(r, g3_map[r["page"]], stop, RUN, trn.GLOSSARY, names), todo))
    if stop.is_set():
        print("Gemini 额度用完了（429），等恢复后重跑同一条接着做")
    write_report(rec_dir)


if __name__ == "__main__":
    main()
