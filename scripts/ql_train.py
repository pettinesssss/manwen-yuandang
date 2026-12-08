"""照乾隆本给真原档造训练数据（v2_1.md 10.5，做法 Claude 定）。词怎么信、怎么改、怎么不用全照 ql_fix.py，这里只管挑面、标段、出文件。

用法：uv run python scripts/ql_train.py build [识别结果目录，默认 book_r4] [--jobs N]   出训练数据
      uv run python scripts/ql_train.py build 04_diff_and_qa/verified_translit           底稿换成段五的定稿转写（12-05 起用这个）
      uv run python scripts/ql_train.py eval [识别结果目录] [--jobs N]     拿验证集 70 面量"训练时算数的词"里错多少

出到 01_data_prep/datasets/（不进 git）：
  ql_train.jsonl  一行一面，比 train.jsonl 多一项 spans：标签里训练时算数的段 [[起, 止], …]（按字符）。没框进去的字照样给模型看，不算对错
  ql_hold.jsonl   留着不训的真原档页（每 200 页留 10 页），训完拿新旧两个模型各认一遍，比和乾隆本的相似度

哪些词算数：ql_fix 判成信得过或改过的词，再去掉两种——
  前面紧挨着"乾隆本有、识别稿没有"的词（可能是模型漏认，接着往下教等于教它漏）；前后都没有对得上的词（多半是碰巧一样）。
标点、占位符、涂掉的字都不算数。页末最后一个词算数时，"写完了"也算数。
哪些面能用：A、B 级，没陷进重复、没写到上限，算数的词占六成以上、至少 20 个；荒字、昃字两册有广禄本答案，整册不用；
和验证集标准答案有连续八个词相同的不用。
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_grade as G  # noqa: E402
import ql_fix as F  # noqa: E402
from book_ocr import load_manifest, load_results  # noqa: E402
from make_datasets import PROMPT  # noqa: E402

ROOT = F.ROOT
SHARE, MIN_WORDS = 0.6, 20
HOLD_EVERY, HOLD = 200, 10
GOLD_CE = ("荒字", "昃字")


def held(page):
    return page % HOLD_EVERY < HOLD


def grams(label):
    ws = re.sub(r"\[(DEL2?|INSERT|PASTE): |\[UNCLEAR\]|[\],.○]", " ", label).split()
    return {tuple(ws[i:i + 8]) for i in range(len(ws) - 7)}


def teachable(cmp, dec):
    """训练时算数的词流下标。"""
    ops = [o for o in cmp[1] if o[0] != "q_edge"]
    good = {i for i, c, *_ in dec if c != "mask"}
    out = set()
    for k, (op, gi, _) in enumerate(ops):
        if not gi or not good.issuperset(gi) or (k and ops[k - 1][0] == "q_only"):
            continue
        if any(0 <= j < len(ops) and ops[j][1] and good.issuperset(ops[j][1]) for j in (k - 1, k + 1)):
            out |= set(gi)
    return out


def make(text, cmp, forms, vocab):
    """→ (标签, spans, 算数的词流下标, dec)"""
    label, dec = F.fix_page(text, cmp, forms, vocab)
    use, seq = teachable(cmp, dec), cmp[0]
    new = {i: w for i, c, _, w, *_ in dec if c == "fix"}
    spans, shift = [], 0
    for i, t in enumerate(seq):
        if t["kind"] != "word":
            continue
        a, b = t["at"]
        w = new.get(i, text[a:b])
        if i in use:
            spans.append([a + shift, a + shift + len(w)])
        shift += len(w) - (b - a)
    words = [i for i, t in enumerate(seq) if t["kind"] == "word"]
    if words and words[-1] in use and re.fullmatch(r"[\s.,;:]*", label[spans[-1][1]:]):
        spans.append([len(label), len(label) + 1])  # 写完了
    return label, spans, use, dec


def why_not(rec, cmp, use, label, banned):
    """这一面为什么不能用；能用返回 ""。"""
    words = [t["w"] for t in cmp[0] if t["kind"] == "word"]
    if rec["ce"] in GOLD_CE:
        return "荒字昃字有广禄本"
    if held(rec["page"]):
        return "留着不训"
    if rec.get("finish") == "length" or G.looping(words):
        return "陷进重复"
    if not cmp[1]:
        return "C 级"
    if len(use) < MIN_WORDS:
        return "算数的词太少"
    if len(use) < SHARE * len(words):
        return "算数的词不到六成"
    if grams(label) & banned:
        return "和验证集有八个词相同"
    return ""


MINOR = re.compile(r"只差圈点，照乾隆本定，原认 (\S+)")


def unminor(text, spans):
    """定稿里"只差圈点、照乾隆本定"的词换回识别原来认的：原档多是老写法，验证集上换了反而错得多（12-05 量的）。"""
    for a, b, _, why in sorted(spans, reverse=True):
        m = MINOR.search(why)
        if m:
            text = text[:a] + m.group(1) + text[b:]
    return text


def load_final(d):
    """定稿转写一册一个 jsonl → 和识别结果一样的 {页码: 记录}；没认出来的页当写到上限，不用。"""
    res = {}
    for f in sorted(Path(d).glob("*_*.jsonl")):
        for r in map(json.loads, f.read_text(encoding="utf-8").splitlines()):
            res[r["page"]] = {"page": r["page"], "ce": r["ce"], "text": unminor(r["text"], r["spans"]),
                              "finish": "length" if r["unread"] else "stop"}
    return res


def dump(name, recs):
    (F.DATA / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8", newline="\n")


def build(res_dir, jobs):
    train, val = F.load("train.jsonl"), F.load("val.jsonl")
    res, man = (load_final(res_dir) if res_dir.name == "verified_translit" else load_results(res_dir)), {int(r["page_1969"]): r for r in load_manifest()}
    pages = sorted(p for p in res if p in man)
    done = F.compare_all([r["label"] for r in train] + [res[p]["text"] for p in pages], jobs)
    forms, vocab = F.build_forms(done[:len(train)])
    banned = set().union(*(grams(r["label"]) for r in val))
    why, by, out, hold, tot = Counter(), {}, [], [], Counter()
    for p, cmp in zip(pages, done[len(train):]):
        rec = res[p]
        label, spans, use, dec = make(rec["text"], cmp, forms, vocab)
        w = why_not(rec, cmp, use, label, banned)
        why[w] += 1
        by.setdefault(rec["ce"], Counter()).update({"页": 1, "用": not w})
        base = {"id": f"p{p:04d}", "page_1969": p, "leaf": rec["ce"], "image": "01_data_prep/" + man[p]["file"], "prompt": PROMPT}
        if rec["ce"] not in GOLD_CE and held(p):
            hold.append(base)
        if not w:
            out.append({**base, "label": label, "spans": spans})
            tot.update({"词": len([t for t in cmp[0] if t["kind"] == "word"]), "算数": len(use),
                        "改过": sum(i in use and c == "fix" for i, c, *_ in dec), "写完": spans[-1][0] == len(label)})
    dump("ql_train.jsonl", out)
    dump("ql_hold.jsonl", hold)
    print(f"全书 {len(pages)} 页，能用 {len(out)} 面，留着不训 {len(hold)} 页")
    print("不能用的：" + "、".join(f"{k} {v}" for k, v in why.most_common() if k))
    print(f"能用的面里共 {tot['词']} 词，算数 {tot['算数']}（{tot['算数'] / tot['词']:.1%}），其中照乾隆本改过的 {tot['改过']}"
          f"（{tot['改过'] / tot['算数']:.1%}）；页末'写完了'也算数的 {tot['写完']} 面")
    print("各册原档能用的面：" + "、".join(f"{c} {n['用']}/{n['页']}" for c, n in by.items()))


def evaluate(hyp_dir, jobs):
    val, train = F.load("val.jsonl"), F.load("train.jsonl")
    hyps = [(hyp_dir / f"{r['id']}.txt").read_text(encoding="utf-8") for r in val]
    done = F.compare_all([r["label"] for r in train] + hyps, jobs)
    forms, vocab = F.build_forms(done[:len(train)])
    n, used, words, end = Counter(), 0, 0, Counter()
    for r, h, cmp in zip(val, hyps, done[len(train):]):
        label, spans, use, dec = make(h, cmp, forms, vocab)
        ws = [t for t in cmp[0] if t["kind"] == "word"]
        if len(use) < max(MIN_WORDS, SHARE * len(ws)):
            continue
        used += 1
        words += len(ws)
        gw = [t["w"] for t in G.ocr_tokens(r["label"]) if t["kind"] in ("word", "unc")]
        match = F.pair([t["w"] for t in cmp[0]], gw)
        for i, c, _, w, *_ in dec:
            if c != "mask":
                k = "算数" if i in use else "去掉的"
                n.update({k: 1, k + "错": match[i] is None or gw[match[i]] != w})
        if spans[-1][0] == len(label):
            end.update({"写完": 1, "写早了": match[len(cmp[0]) - 1] != len(gw) - 1})
    print(f"验证集 70 面里能用 {used} 面，共 {words} 词，算数 {n['算数']}（{n['算数'] / words:.1%}），里面错的 {n['算数错'] / n['算数']:.2%}")
    print(f"这里多去掉的（挨着漏词的、孤零零的）{n['去掉的']} 词，里面错的 {n['去掉的错'] / max(1, n['去掉的']):.2%}")
    print(f"教'写完了'的 {end['写完']} 面，其中标准答案后面还有字的 {end['写早了']} 面")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["build", "eval"])
    ap.add_argument("dir", nargs="?")
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    if a.mode == "build":
        build(Path(a.dir or ROOT / "03_ocr_outputs/book_r4"), a.jobs)
    else:
        evaluate(Path(a.dir or ROOT / "03_ocr_outputs/val_bench/r4_2_q8"), a.jobs)
