"""MANROTO（乾隆本《满文老档》）按 v2.1 4.2 归一，建能按文字查找的索引。

用法：
  uv run python scripts/ql_index.py build                 归一，写 04_diff_and_qa/qianlong_index/manroto_norm.tsv
  uv run python scripts/ql_index.py search "cooha be waki" [条数]   按文字找乾隆本里最像的几处

归一（4.2，Claude 定）：小写；U"→ū、S"→š、Z"→ž（Z" 4.2 没写，照同一套记号推的）；TS'、G' 的送气记号照留；
行首 # 和 82/83 这类页码记号单独存，不进比对文本；---、< >、( )、%、单独的 * 当"不确定"：
  --- 和 < > 变成缺文记号 [GAP]；( ) 里的词、带 % 或 * 的词照留，记上"不确定"。
没有行号的行是上一行折下来的词，接回上一行。
查找（Claude 定）：词按 SEARCH_MAP 抹平小差别后去掉空格连成一串，取 K 个字母一段做指纹，按"对角线"投票
（乾隆本位置 − 查询位置），所以分写、连写不同也找得到。
"""
import re
import sys
import unicodedata
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "00_raw_sources" / "MANROTO.txt"
OUT = ROOT / "04_diff_and_qa" / "qianlong_index" / "manroto_norm.tsv"

LINE = re.compile(r"^f?(\d{3})(\d{4})(\d{2})(?:\s|$)")
REIGN = {"1": "太祖朝", "2": "太宗天聪朝", "3": "太宗崇德朝"}
GAP = "[GAP]"
# 查找用的抹平：小差别各并成一个字母，另把 f 并进 b（老满文 -bi / 新满文 -fi），ž 并进 j，去掉送气记号
SEARCH_MAP = str.maketrans({"d": "t", "g": "k", "h": "k", "o": "u", "ū": "u", "e": "a", "š": "s", "p": "b",
                            "f": "b", "ž": "j", "'": None, '"': None})
K = 10


def norm_word(w):
    w = w.replace('U"', "ū").replace('S"', "š").replace('Z"', "ž")
    return unicodedata.normalize("NFC", w.lower())


def read_lines(path=SRC):
    """[(loc9, 卷, 页, 行, 原文)]；没有行号的折行接回上一行。"""
    out = []
    for raw in path.read_text(encoding="latin-1").splitlines():
        m = LINE.match(raw)
        if m:
            out.append([m.group(1) + m.group(2) + m.group(3), int(m.group(1)), int(m.group(2)), int(m.group(3)),
                        raw[m.end():].strip()])
        elif raw.strip() and out:
            out[-1][4] += " " + raw.strip()
    return [tuple(x) for x in out]


def parse_line(text, in_paren=False):
    """一行 → (词表, 记号表, 括号状态)。词表每项 (词, 不确定说明)；记号表每项 (记号, 在第几个词前)。"""
    words, marks = [], []
    text = re.sub(r"<[^>]*>", " --- ", text)
    for t in text.split():
        if t == "#" or re.search(r"\d", t):
            marks.append((t, len(words)))
            continue
        if re.fullmatch(r"-{2,}", t):
            words.append((GAP, "乾隆本缺文"))
            continue
        opened, closed = t.startswith("("), t.endswith(")") or t.endswith(");")
        t = t.strip("()")
        if opened:
            in_paren = True
        w = re.sub(r"[,;:.!]+$", "", t)
        why = []
        if in_paren:
            why.append("乾隆本括号里的字")
        if "%" in w:
            why.append("带 %")
        if "*" in w:
            why.append("带 *")
        w = w.replace("%", "").replace("*", "")
        if closed:
            in_paren = False
        if not re.search(r"[A-Z]", w):
            if t.strip(",;:.!") in ("*", "**", "*."):
                words.append((GAP, "乾隆本单独的 *"))
            continue
        w = norm_word(w)
        if '"' in w:
            why.append('带少见的 " 记号')
        words.append((w, "；".join(why)))
    return words, marks, in_paren


def build(path=SRC, out=OUT):
    out.parent.mkdir(parents=True, exist_ok=True)
    rows, n, paren = [], 0, False
    for loc, vol, page, ln, text in read_lines(path):
        words, marks, paren = parse_line(text, paren)
        n += sum(1 for w, _ in words if w != GAP)
        shown = " ".join(w + ("?" if why else "") for w, why in words)
        rows.append("\t".join([loc, str(vol), str(page), str(ln), shown, " ".join(f"{m}@{i}" for m, i in marks)]))
    out.write_text("loc\tvol\tpage\tline\ttext\tmarks\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return len(rows), n


class Qianlong:
    """全文词流 + 指纹索引。toks[k] = (词, 不确定说明, 行序号)；lines[行序号] = (loc9, 卷, 页, 行)。"""

    def __init__(self, path=SRC):
        self.lines, self.toks, paren = [], [], False
        for loc, vol, page, ln, text in read_lines(path):
            words, marks, paren = parse_line(text, paren)
            li = len(self.lines)
            self.lines.append((loc, vol, page, ln))
            self.toks += [(w, why, li) for w, why in words]
        chars, owner = [], []
        for k, (w, _, _) in enumerate(self.toks):
            if w == GAP:
                continue
            s = w.translate(SEARCH_MAP)
            chars.append(s)
            owner += [k] * len(s)
        self.skel = "".join(chars)
        self.owner = np.array(owner, dtype=np.int32)
        h = kmer_hashes(self.skel)
        self.order = np.argsort(h, kind="stable")
        self.sorted_h = h[self.order]

    def where(self, k):
        loc, vol, page, ln = self.lines[self.toks[k][2]]
        return loc, vol, page, ln

    def candidates(self, words, top=3, bin_w=48, max_hits=300):
        """一串词 → [(票数, 乾隆本起词号, 止词号)]，按票数从多到少。"""
        q = "".join(w.translate(SEARCH_MAP) for w in words)
        if len(q) < K:
            return []
        qh = kmer_hashes(q)
        lo = np.searchsorted(self.sorted_h, qh, "left")
        hi = np.searchsorted(self.sorted_h, qh, "right")
        diags = []
        for i, (a, b) in enumerate(zip(lo, hi)):
            if 0 < b - a <= max_hits:
                diags.append(self.order[a:b] - i)
        if not diags:
            return []
        d = np.concatenate(diags)
        bins = d // bin_w
        ub, cnt = np.unique(bins, return_counts=True)
        # 相邻两格合起来算，免得对角线正好落在格子边上被分成两半
        score = cnt.astype(np.int64).copy()
        idx = {b: i for i, b in enumerate(ub)}
        for i, b in enumerate(ub):
            j = idx.get(b + 1)
            if j is not None:
                score[i] += cnt[j]
        out, taken = [], []
        for i in np.argsort(-score, kind="stable"):
            b = ub[i]
            if any(abs(b - t) <= len(q) // bin_w + 2 for t in taken):
                continue
            taken.append(b)
            sel = d[(bins == b) | (bins == b + 1)]
            start = int(np.median(sel))
            a = self.owner[max(0, min(start, len(self.owner) - 1))]
            z = self.owner[max(0, min(start + len(q) - 1, len(self.owner) - 1))]
            out.append((int(score[i]), int(a), int(z) + 1))
            if len(out) >= top:
                break
        return out


def kmer_hashes(s):
    """每个起点上 K 个字母的指纹（多项式哈希，int64 溢出无所谓，只用来比相等）。"""
    a = np.frombuffer(s.encode("utf-32-le"), dtype=np.uint32).astype(np.int64)
    if len(a) < K:
        return np.zeros(0, dtype=np.int64)
    h = np.zeros(len(a) - K + 1, dtype=np.int64)
    with np.errstate(over="ignore"):
        for j in range(K):
            h = h * np.int64(1000003) + a[j:len(a) - K + 1 + j]
    return h


def fmt_loc(vol, page, ln):
    s = str(vol)
    return f"{REIGN.get(s[0], '')}第{int(s[1:])}卷 第{page}页第{ln}行"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "build":
        n_lines, n_words = build()
        print(f"乾隆本归一完：{n_lines} 行，{n_words} 词 → {OUT}")
    elif cmd == "search":
        words = [unicodedata.normalize("NFC", w.lower()) for w in sys.argv[2].split()]
        top = int(sys.argv[3]) if len(sys.argv) > 3 else 5
        ql = Qianlong()
        for votes, a, z in ql.candidates(words, top):
            loc, vol, page, ln = ql.where(a)
            text = " ".join(w for w, _, _ in ql.toks[a:z])
            print(f"[{votes} 票] {loc} {fmt_loc(vol, page, ln)}：{text}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
