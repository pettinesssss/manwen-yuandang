"""统一白话里的汗号写法，不调模型（2026-12-07 制作人定写法，做法 Claude 定）。

制作人定：sure han → 淑勒汗；sure kundulen han → 淑勒昆都侖汗；genggiyen han → 英明汗；kundulen genggiyen han → 昆都侖英明汗。
names 里这几个词报的旧写法跟着换。只在这一页满文里真有那串汗号时，才把白话里的别种写法换掉；同一种写法在这一页可能归两串汗号的（英明昆都侖汗）不换。
"大英明汗"（amba genggiyen han）、"英明的汗"这类带字的不动。换完重新检查，不过的不比原来多才收；原稿第一次换时存进 run/<册>/before_han/，pages.jsonl 追加一行（"han": true）。

用法：python scripts/tr_han.py [--dry]
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_card as tc  # noqa: E402
import tr_names_alias as na  # noqa: E402
import tr_run as tr  # noqa: E402

RUN = tr.ROOT / "05_translation" / "run"
TITLE = {"sure", "kundulen", "genggiyen"}
RULE = {
    "sure han": ("淑勒汗", ["天聰汗", "聰睿汗", "聰明汗", "聰敏汗"]),
    "sure kundulen han": ("淑勒昆都侖汗", ["聰睿昆都侖汗", "聰睿恭敬汗", "聰敏昆都侖汗", "聰睿的昆都侖汗", "聰敏的昆都侖汗",
                                         "聰明昆都侖汗", "英明昆都侖汗", "英明的昆都侖汗", "淑勒恭敬汗"]),
    "genggiyen han": ("英明汗", ["耿格延汗", "庚吉延汗", "庚吉顏汗", "庚寅汗", "耿吉延汗"]),
    "kundulen genggiyen han": ("昆都侖英明汗", ["昆都侖耿格延汗", "昆都侖耿吉延汗", "昆都侖庚吉延汗", "昆都侖庚寅汗",
                                              "英明昆都侖汗", "恭敬英明汗"]),
}


def seqs(gl):
    """汗号串：词号 -> 这个词所在的那串（sure han 等）"""
    toks = [tc.norm(str(g.get("tok", ""))).rstrip("*") for g in gl]
    out = {}
    for i, t in enumerate(toks):
        if t == "han":
            j = i
            while j > 0 and toks[j - 1] in TITLE:
                j -= 1
            if j < i:
                for k in range(j, i + 1):
                    out[k] = " ".join(toks[j:i + 1])
    return out


PART = {"sure": "淑勒", "kundulen": "昆都侖", "genggiyen": "英明"}


def fix_names(tr_, where):
    """names 里汗号那几个词报的旧写法跟着换（庚吉延 → 英明、天聰 → 淑勒），不然检查报"白话里没有"。"""
    gl, n = tr_.get("gloss", []), 0
    for e in tr_.get("names", []):
        i, zh = e.get("i"), str(e.get("zh", "")).strip()
        if not isinstance(i, int) or i not in where or where[i] not in RULE:
            continue
        want, alts = RULE[where[i]]
        tok = tc.norm(str(gl[i].get("tok", ""))).rstrip("*")
        if zh in alts:
            e["zh"], n = want, n + 1
        elif tok in PART and zh in {a[:-1] for a in alts} | {a.removesuffix("汗")[:len(a) - 1] for a in alts}:
            e["zh"], n = PART[tok], n + 1
        elif tok in PART and any(zh and zh in a and zh not in want for a in alts):
            e["zh"], n = PART[tok], n + 1
    return n


def unify(bh, found):
    m = {}
    for s in set(found.values()) & RULE.keys():
        want, alts = RULE[s]
        for a in alts:
            m.setdefault(a, set()).add(want)
    m = {a: w.pop() for a, w in m.items() if len(w) == 1}
    n = 0
    for a in sorted(m, key=len, reverse=True):
        n += bh.count(a)
        bh = bh.replace(a, m[a])
    for want, _ in RULE.values():
        bh = bh.replace(f"{want}（{want}）", want)
    return bh, n


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    stat = Counter()
    for b in na.books():
        d = RUN / b
        if not (d / "pages.jsonl").exists():
            continue
        last = {}
        for ln in (d / "pages.jsonl").read_text(encoding="utf-8").splitlines():
            x = json.loads(ln)
            last[x["key"]] = x
        lines = []
        for key, x in last.items():
            out = d / "out" / f"{key}.json"
            old_text = out.read_text(encoding="utf-8")
            tr_ = json.loads(old_text)
            where = seqs(tr_.get("gloss", []))
            new_bh, n = unify(str(tr_.get("baihua", "")), where)
            if not n:
                continue
            card = json.loads((d / "cards" / f"{key}.json").read_text(encoding="utf-8"))
            of = sum(p["fail"] for p in tr.tk.check(card, tr_, tr.GLOSSARY, tr.NAMES)["problems"])
            tr_["baihua"] = new_bh
            fix_names(tr_, where)
            rep = tr.tk.check(card, tr_, tr.GLOSSARY, tr.NAMES)
            if sum(p["fail"] for p in rep["problems"]) > of:
                stat["换完问题变多，不收"] += 1
                continue
            stat["收的页"] += 1
            stat["换的处数"] += n
            if dry:
                continue
            before = d / "before_han" / f"{key}.json"
            if not before.exists():
                before.parent.mkdir(exist_ok=True)
                before.write_text(old_text, encoding="utf-8")
            out.write_text(json.dumps(tr_, ensure_ascii=False, indent=1), encoding="utf-8")
            lines.append(json.dumps({**x, "pass": rep["pass"], "problems": rep["problems"],
                                     "wenyan": rep["wenyan_per100"], "han": True}, ensure_ascii=False))
        if lines:
            with open(d / "pages.jsonl", "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            tr.report(b, tr.book_pages(b))
    print(("（只数没写）" if dry else "") + "，".join(f"{k} {v}" for k, v in stat.items()))


if __name__ == "__main__":
    main()
