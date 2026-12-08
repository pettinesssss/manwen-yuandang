"""两份识别结果逐词比对，列出对不上的地方；再把看图定下的读法写回，出定稿。

用法：
  uv run python scripts/ocr_compare.py diff  <正本目录> <对照目录> <出 disputes.jsonl>
  uv run python scripts/ocr_compare.py odd   <正本目录> <出 disputes.jsonl>
  uv run python scripts/ocr_compare.py apply <正本目录> <disputes.jsonl,...> <裁定.jsonl,...> <定稿目录>
  uv run python scripts/ocr_compare.py conflicts <disputes.jsonl,...> <GPT 裁定,...> <第二裁判裁定,...> <出 conflicts.jsonl>
odd：正本里带怪字符的词（拉丁转写里不该有的外文字母、带怪符号的字母）也记成"不一致"，对照一栏留空，交看图裁定。
看不见的字符（软连字符、零宽空格等）在读入时一律去掉。
diff：按页逐词比（换行算一个记号），每处不一致记一条：页、正本第几行、正本这几个词、对照那几个词、整行原文。
apply：裁定文件每行 {"id":..., "reading":"..."}，reading 是看图定下的这几个词（可以为空串）；
       没有裁定的保留正本原样；几个文件用逗号隔开；同一处被两条争议盖住时只认先出现的那条。定稿目录里每页一个 .txt。
conflicts：两位裁判都裁了、读法不一样的（省略号写法不同不算）列出来，每条带册、书页、行；
       标签那边按这个把所在的面标成待查。定稿照旧用 GPT 的裁定。
"""
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

NL = "\n"
FOLIO_IN = re.compile(r"[A-Z]?\d+[ab]?/[A-Z]?\d+[ab]?")  # 叶码：裁定不许改动它
INVISIBLE = re.compile("[\u00ad\u200b\u200c\u200d\u2060\ufeff]")
# 转写里正常会出现的字符；注号（註…）和括号里的汉字记号另算
OK_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,;:*()【】…/'\"-?!○ūšž")


def toks(text):
    out = []
    for line in INVISIBLE.sub("", unicodedata.normalize("NFC", text)).replace("\r", "").split("\n"):
        w = line.split()
        if w:
            out += w + [NL]
    return out


def lines_of(t):
    lines = [[]]
    for x in t:
        if x == NL:
            lines.append([])
        else:
            lines[-1].append(x)
    return [" ".join(l) for l in lines if l]


def diff_page(a, b):
    """a=正本记号, b=对照记号。返回 [(i1, i2, b片段)]，i 是 a 里的位置。"""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [(i1, i2, b[j1:j2]) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"]


def main_diff(main_dir, ref_dir, out):
    n = 0
    with open(out, "w", encoding="utf-8") as f:
        for p in sorted(Path(main_dir).glob("*.txt")):
            r = Path(ref_dir) / p.name
            if not r.exists():
                continue
            a = toks(p.read_text(encoding="utf-8"))
            b = toks(r.read_text(encoding="utf-8"))
            for k, (i1, i2, bseg) in enumerate(diff_page(a, b)):
                line_no = a[:i1].count(NL)
                line_text = " ".join(x for x in _line_tokens(a, line_no))
                f.write(json.dumps({
                    "id": f"{p.stem}#{k}", "page": p.stem, "i1": i1, "i2": i2, "line": line_no + 1,
                    "main": " ".join(x for x in a[i1:i2] if x != NL), "ref": " ".join(x for x in bseg if x != NL),
                    "main_nl": a[i1:i2].count(NL), "ref_nl": bseg.count(NL), "line_text": line_text,
                }, ensure_ascii=False) + "\n")
                n += 1
    print(f"不一致 {n} 处 → {out}")


def main_odd(main_dir, out):
    n = 0
    with open(out, "w", encoding="utf-8") as f:
        for p in sorted(Path(main_dir).glob("*.txt")):
            a = toks(p.read_text(encoding="utf-8"))
            for i, w in enumerate(a):
                if w == NL:
                    continue
                core = re.sub(r"[(（][註注\u4e00-\u9fff][^)）]*[)）]", "", w)  # 注号、括号汉字记号另算
                if all(c in OK_CHARS for c in core):
                    continue
                line_no = a[:i].count(NL)
                f.write(json.dumps({
                    "id": f"{p.stem}#odd{i}", "page": p.stem, "i1": i, "i2": i + 1, "line": line_no + 1,
                    "main": w, "ref": "", "main_nl": 0, "ref_nl": 0,
                    "line_text": " ".join(_line_tokens(a, line_no)),
                }, ensure_ascii=False) + "\n")
                n += 1
    print(f"怪字符 {n} 处 → {out}")


def _line_tokens(a, line_no):
    cur = 0
    out = []
    for t in a:
        if t == NL:
            if cur == line_no:
                return out
            cur += 1
            continue
        if cur == line_no:
            out.append(t)
    return out


def canon(s):
    """比较用：空白合并，省略号不管写成 …… 还是 ......、... 都算一样。"""
    return " ".join(re.sub(r"(?:…|\.{3,})+", "…", s).split())


def load_rulings(rulings):
    """裁定按 (编号, GPT 原文, 对照原文) 记；老格式没有原文的只按编号。"""
    rul = {}
    for fn in str(rulings).split(","):
        for line in open(fn, encoding="utf-8"):
            if line.strip():
                d = json.loads(line)
                rul[(d["id"], d.get("main"), d.get("ref"))] = d["reading"]
    return rul


def ruling_for(rul, d):
    k = (d["id"], d["main"], d["ref"])
    return rul[k] if k in rul else rul.get((d["id"], None, None))


def main_apply(main_dir, disputes, rulings, out_dir):
    rul = load_rulings(rulings)
    by_page = {}
    for fn in str(disputes).split(","):
        for line in open(fn, encoding="utf-8"):
            d = json.loads(line)
            r = ruling_for(rul, d)
            if r is not None and FOLIO_IN.findall(d["main"]) != FOLIO_IN.findall(r):
                print(f"  不采用（会改动叶码）：{d['id']} {d['main']!r} → {r!r}")
                r = None
            if r is not None:
                d["reading"] = r
                by_page.setdefault(d["page"], []).append(d)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    changed = 0
    linemap = {}  # 页 → {正本第几行: 定稿第几行}；读法把几行并成一行、整行删掉时两边行号会错开
    for p in sorted(Path(main_dir).glob("*.txt")):
        a = toks(p.read_text(encoding="utf-8"))
        ln, cur = [], 1  # 每个记号属于正本第几行
        for t in a:
            ln.append(cur)
            cur += t == NL
        taken, keep = set(), []
        for d in by_page.get(p.stem, []):  # 同一处被两条盖住时只认先出现的
            span = set(range(d["i1"], max(d["i2"], d["i1"] + 1)))
            if not span & taken:
                taken |= span
                keep.append(d)
        for d in sorted(keep, key=lambda d: -d["i1"]):  # 从后往前替换，位置不乱
            keep_nl = [NL] * d["main_nl"]  # 正本里这一段跨的换行原样保留在末尾
            new = d["reading"].split() + keep_nl
            if new != a[d["i1"]:d["i2"]]:
                changed += 1
            a[d["i1"]:d["i2"]] = new
            ln[d["i1"]:d["i2"]] = [d["line"]] * len(new)
        m, fl, words = {}, 1, False
        for t, l in zip(a, ln):
            if t == NL:
                fl += words
                words = False
            else:
                words = True
                m.setdefault(l, fl)
        linemap[p.stem] = m
        (out / p.name).write_text("\n".join(lines_of(a)).strip() + "\n", encoding="utf-8")
    (out / "_linemap.json").write_text(json.dumps(linemap), encoding="utf-8")
    print(f"按裁定改了 {changed} 处 → {out}")


def main_conflicts(disputes, rul_a, rul_b, out):
    from guanglu_ocr import OFFSET
    ra, rb = load_rulings(rul_a), load_rulings(rul_b)
    n = agree = miss = 0
    with open(out, "w", encoding="utf-8") as f:
        for fn in str(disputes).split(","):
            for line in open(fn, encoding="utf-8"):
                d = json.loads(line)
                a, b = ruling_for(ra, d), ruling_for(rb, d)
                if a is None or b is None:
                    miss += 1
                    continue
                if canon(a) == canon(b):
                    agree += 1
                    continue
                vol, pdf = map(int, d["page"].split("_"))
                f.write(json.dumps({
                    "id": d["id"], "page": d["page"], "vol": vol, "book_page": pdf - OFFSET[vol], "line": d["line"],
                    "main_nl": d["main_nl"], "main": d["main"], "ref": d["ref"], "gpt": a, "second": b,
                    "line_text": d["line_text"]}, ensure_ascii=False) + "\n")
                n += 1
    print(f"两位裁判一致 {agree} 处，不一致 {n} 处，有一位没裁 {miss} 处 → {out}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1] == "conflicts":
        main_conflicts(*sys.argv[2:6])
    elif sys.argv[1] == "diff":
        main_diff(*sys.argv[2:5])
    elif sys.argv[1] == "odd":
        main_odd(*sys.argv[2:4])
    else:
        main_apply(*sys.argv[2:6])
