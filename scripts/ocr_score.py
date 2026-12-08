"""拿标准答案给识别结果打分：字符错误率，加变音字母、符号、叶码各自保住了几个。

用法：uv run python scripts/ocr_score.py <标准答案目录> <结果目录> [<结果目录> ...]
两边按同名 .txt 配对。空格连写成一个、首尾空白去掉、NFC 规范化后再比；换行算一个字符。
"""
import re
import sys
import unicodedata
from pathlib import Path

LEAF = re.compile(r"\b[A-Z]?\d+[ab]?/[A-Z]?\d+[ab]?\b")
SPECIAL = set("*()【】…,.")


def norm(s):
    s = unicodedata.normalize("NFC", s).replace("\r", "")
    return "\n".join(" ".join(l.split()) for l in s.split("\n") if l.strip())


def align(a, b):
    """编辑距离 + 回溯出对齐，返回 (距离, gold 里每个字符是否被原样保住)。"""
    n, m = len(a), len(b)
    prev = list(range(m + 1))
    rows = [prev]
    for i in range(1, n + 1):
        cur = [i] + [0] * m
        ai = a[i - 1]
        for j in range(1, m + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ai != b[j - 1]))
        rows.append(cur)
        prev = cur
    kept = [False] * n
    i, j = n, m
    while i and j:
        if rows[i][j] == rows[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            kept[i - 1] = a[i - 1] == b[j - 1]
            i, j = i - 1, j - 1
        elif rows[i][j] == rows[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return rows[n][m], kept


def score(gold, hyp):
    d, kept = align(gold, hyp)
    dia = [k for c, k in zip(gold, kept) if ord(c) > 127 and c.isalpha()]
    sym = [k for c, k in zip(gold, kept) if c in SPECIAL]
    leaves = LEAF.findall(gold)
    return {
        "chars": len(gold), "dist": d, "cer": d / max(1, len(gold)),
        "dia": (sum(dia), len(dia)), "sym": (sum(sym), len(sym)),
        "leaf": (sum(1 for x in leaves if x in hyp), len(leaves)),
        "lines": (hyp.count("\n") + 1, gold.count("\n") + 1),
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    gold_dir = Path(sys.argv[1])
    golds = sorted(gold_dir.glob("*.txt"))
    for d in map(Path, sys.argv[2:]):
        tot = {"chars": 0, "dist": 0, "dia": [0, 0], "sym": [0, 0], "leaf": [0, 0]}
        print(f"== {d}")
        for g in golds:
            h = d / g.name
            if not h.exists():
                print(f"  {g.stem}: 没有结果")
                continue
            r = score(norm(g.read_text(encoding="utf-8")), norm(h.read_text(encoding="utf-8")))
            print(f"  {g.stem}: 错字率 {r['cer']:.2%}  变音字母 {r['dia'][0]}/{r['dia'][1]}  "
                  f"符号 {r['sym'][0]}/{r['sym'][1]}  叶码 {r['leaf'][0]}/{r['leaf'][1]}  行数 {r['lines'][0]}/{r['lines'][1]}")
            tot["chars"] += r["chars"]
            tot["dist"] += r["dist"]
            for k in ("dia", "sym", "leaf"):
                tot[k][0] += r[k][0]
                tot[k][1] += r[k][1]
        if tot["chars"]:
            print(f"  合计: 错字率 {tot['dist'] / tot['chars']:.2%}  变音字母 {tot['dia'][0]}/{tot['dia'][1]}  "
                  f"符号 {tot['sym'][0]}/{tot['sym'][1]}  叶码 {tot['leaf'][0]}/{tot['leaf'][1]}")


if __name__ == "__main__":
    main()
