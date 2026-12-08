"""照乾隆本改识别稿，给真原档造训练答案（做法 Claude 定，制作人 2026-12-02 同意先拿验证集试）。

用法：uv run python scripts/ql_fix.py eval [识别结果目录] [--jobs N] [--cases 出错例子.txt]
  拿验证集 70 面量：改前改后错字率、信得过的词占多少、里面错多少、有没有把原档真不一样的词改成乾隆本那样。

每个识别出来的词分三种：
  ok   信得过：和乾隆本一样，或就是原档对那个词的写法
  fix  改过：只差圈点（图上写得一样）或差一两个字母，照乾隆本定词，写法换成原档的
  mask 信不过：差得远、多出来、漏掉的地方（多半是乾隆本删改过），或残缺处；训练时不算这几个词
涂掉的字乾隆本里没有，不比、不改，也不算进上面三种。
原档的写法从训练集学：广禄本标签和乾隆本对齐，记下乾隆本的每个词在原档里写成过什么（forms）。没见过的词只换 f→b。
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_grade as G  # noqa: E402
import ql_align as A  # noqa: E402
import val_score as V  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "01_data_prep/datasets"
NEAR = 0.4  # 差的字母数不超过词长的四成，才当成认错（Claude 定）


def load(name):
    return [json.loads(l) for l in (DATA / name).read_text(encoding="utf-8").splitlines() if l.strip()]


_QL = None


def _init():
    global _QL
    _QL = G.Qianlong()


def compare(text):
    """→ (词流, [(操作, 词流下标, 乾隆本的词)], 分级)；找不到位置的操作表是空的。"""
    res = A.compare_face({"toks": G.ocr_tokens(text)}, _QL)
    b = res["best"]
    g = A.grade(b["sim"], b["compared"], A.located(b, res["cands"])) if b else "C"
    ops = [] if g == "C" else [(op, gi, [_QL.toks[k][0] for k in qj]) for op, gi, qj in b["ops"]]
    return res["seq"], ops, g


def compare_all(texts, jobs):
    with ProcessPoolExecutor(jobs, initializer=_init) as ex:
        return list(ex.map(compare, texts, chunksize=4))


def build_forms(compared):
    """广禄本标签对乾隆本 → {乾隆本的词: {原档写法: 次数}}，和原档里出现过的词。"""
    forms, vocab = defaultdict(Counter), Counter()
    for seq, ops, _ in compared:
        vocab.update(t["w"] for t in seq if t["kind"] == "word")
        for op, gi, q in ops:
            if op in ("same", "minor", "spell") and len(gi) == len(q) == 1:
                forms[q[0]][seq[gi[0]]["w"]] += 1
    return forms, vocab


def old_forms(q, forms):
    """乾隆本这个词在原档里可能的写法，常见的在前。"""
    if q in forms:
        return [w for w, _ in forms[q].most_common()]
    return list(dict.fromkeys([re.sub(r"(?<=.)f(?=[iu])", "b", q), q]))


SAME = ("same", "minor", "spell", "merge", "split")


def decide(h, q, op, forms, vocab, flank=False):
    """识别成 h、对上乾隆本的 q → (类, 用哪个词)。制作人 2026-12-02：乾隆本的毛病是删改和拼写，别的影响不大。
    所以拼写换成原档的，删改不用。
    flank：前后各一个词都对得上。验证集上这种地方，h 在原档里没见过的 37 处有 33 处是乾隆本对，照改；
    h 是原档里有的词时只有四分之三是乾隆本对，别的多半是删改，不用。"""
    known = old_forms(q, forms)
    if op == "same" or h in known:
        return "ok", h
    if q not in forms and op != "sub":
        return "mask", h  # 没学过这个词在原档里怎么写，不敢换
    best = min(known, key=lambda w: A.lev(h, w))  # 一样近时取常见的
    if op == "minor":
        return "fix", best  # waka/waha、tere/dere：没有圈点时图上写得一样，读音照乾隆本定
    if op == "sub" and flank and h not in vocab:
        return "fix", best
    if h in vocab or A.lev(h, best) > (1 if op == "spell" else NEAR * max(len(h), len(best))):
        return "mask", h  # h 自己就是原档里有的词，或差得多：分不清是认错还是乾隆本改了
    return "fix", best


def fix_page(text, cmp, forms, vocab):
    """→ (改过的全文, [(词流下标, 类, 原来的词, 用的词, 乾隆本的词, 操作)])"""
    seq, ops, _ = cmp
    dec, edits = [], []
    for k, (op, gi, q) in enumerate(ops):
        if not gi or seq[gi[0]]["kind"] != "word":
            continue
        if op in ("merge", "split"):
            dec += [(i, "ok", seq[i]["w"], seq[i]["w"], " ".join(q), op) for i in gi]
        elif op == "spell" and not q:
            dec.append((gi[0], "ok", seq[gi[0]]["w"], seq[gi[0]]["w"], "", op))
        elif len(gi) == len(q) == 1:
            t = seq[gi[0]]
            c, w = decide(t["w"], q[0], op, forms, vocab,
                          0 < k < len(ops) - 1 and ops[k - 1][0] in SAME and ops[k + 1][0] in SAME)
            dec.append((gi[0], c, t["w"], w, q[0], op))
            if c == "fix":
                edits.append((t["at"], w))
        else:
            dec += [(i, "mask", seq[i]["w"], seq[i]["w"], " ".join(q), op) for i in gi]
    if not ops:
        dec = [(i, "mask", t["w"], t["w"], "", "none") for i, t in enumerate(seq) if t["kind"] == "word"]
    for (a, b), w in sorted(edits, reverse=True):
        text = text[:a] + w + text[b:]
    return text, dec


def pair(h, g):
    """识别词和标准答案的词按字母差多少对齐。返回 h 每个词对上的答案词下标，没对上的是 None。"""
    n, m = len(h), len(g)
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    P = [[""] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        for j in range(m + 1):
            if not i and not j:
                continue
            c = []
            if i and j:
                c.append((D[i - 1][j - 1] + 1.2 * A.lev(h[i - 1], g[j - 1]) / max(len(h[i - 1]), len(g[j - 1])), "s"))
            if i:
                c.append((D[i - 1][j] + 0.7, "h"))
            if j:
                c.append((D[i][j - 1] + 0.7, "g"))
            D[i][j], P[i][j] = min(c)
    out, i, j = [None] * n, n, m
    while i or j:
        p = P[i][j]
        if p == "s":
            i, j = i - 1, j - 1
            out[i] = j
        elif p == "h":
            i -= 1
        else:
            j -= 1
    return out


def evaluate(hyp_dir, jobs, cases):
    val, train = load("val.jsonl"), load("train.jsonl")
    hyps = [(hyp_dir / f"{r['id']}.txt").read_text(encoding="utf-8") for r in val]
    n, k = len(train), len(val)
    done = compare_all([r["label"] for r in train] + [r["label"] for r in val] + hyps, jobs)
    forms, vocab = build_forms(done[:n])
    print(f"从 {n} 面训练页学到 {len(forms)} 个乾隆本词的原档写法")
    tot, cls, left, var, per, lines = Counter(), Counter(), Counter(), Counter(), [], []
    for r, h, gold, cmp in zip(val, hyps, done[n:n + k], done[n + k:]):
        new, dec = fix_page(h, cmp, forms, vocab)
        a, b = V.score_page(r["label"], h), V.score_page(r["label"], new)
        tot.update({"前": a["dist"], "后": b["dist"], "字": a["chars"], cmp[2]: 1})
        per.append((a["dist"], b["dist"]))
        # 标准答案里和乾隆本真不一样的词（改动，不是写法差别）
        real = {i for op, gi, _ in gold[1] if op in A.FULL_OPS for i in gi}
        gw = [t["w"] for t in gold[0]]
        match = pair([t["w"] for t in cmp[0]], gw)
        for i, c, old, w, q, op in dec:
            g = None if match[i] is None else gw[match[i]]
            cls.update({(c, "总"): 1, (c, "前对"): old == g, (c, "后对"): w == g,
                        (c, "改坏"): old == g != w, (c, "改好"): old != g == w})
            if c != "mask" and w != g:
                left[c, op] += 1
                lines.append(f"{r['id']} {c} {op}：模型 {old} → 用 {w}，乾隆本 {q}，答案 {g}")
            if match[i] in real:
                var.update({"总": 1, c: 1, "前对": old == g, "后对": w == g,
                            "照抄": c != "mask" and w != g and bool(q) and A.spell_eq(w, q)})
                lines.append(f"{r['id']} 真异文 {c} {op}：模型 {old} → 用 {w}，乾隆本 {q}，答案 {g}")
    cs = ("ok", "fix", "mask")
    N = sum(cls[c, "总"] for c in cs)
    print(f"模型稿分级：A {tot['A']}、B {tot['B']}、C {tot['C']}")
    print(f"整页错字率：改前 {tot['前'] / tot['字']:.2%}，改后 {tot['后'] / tot['字']:.2%}；"
          f"变好 {sum(b < a for a, b in per)} 面，变差 {sum(b > a for a, b in per)} 面")
    for c in cs:
        t = cls[c, "总"] or 1
        print(f"{c:5} {t:5} 词 {t / N:6.1%}  改前对 {cls[c, '前对'] / t:6.1%}  改后对 {cls[c, '后对'] / t:6.1%}  "
              f"改好 {cls[c, '改好']}  改坏 {cls[c, '改坏']}")
    use = cls["ok", "总"] + cls["fix", "总"]
    print(f"能拿来训练的词 {use}（{use / N:.1%}），里面错的 {1 - (cls['ok', '后对'] + cls['fix', '后对']) / use:.2%}；"
          f"全部词改前错 {1 - sum(cls[c, '前对'] for c in cs) / N:.2%}")
    print(f"原档和乾隆本真不一样的词 {var['总']} 个（模型认对 {var['前对']}，改完还对 {var['后对']}）：信得过 {var['ok']}、"
          f"改过 {var['fix']}、不用 {var['mask']}；写成乾隆本那样的 {var['照抄']}")
    print("还错着的词按来历：", dict(left.most_common()))
    if cases:
        Path(cases).write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["eval"])
    ap.add_argument("hyp", nargs="?", default=str(ROOT / "03_ocr_outputs/val_bench/r3_s2b_400_q8"))
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--cases")
    a = ap.parse_args()
    evaluate(Path(a.hyp), a.jobs, a.cases)
