"""注释、转写疑点里引的满文整句，和乾隆本一样、我们这一册的定稿转写里又没有的，删掉换成「……」，解释留着
（发布检查第 3 条：乾隆本原文只许在异文那层；荒字、昃字引的多是当初翻译用的广禄本转写。制作人 2026-12-08 同意，做法 Claude 定）。

用法：python scripts/tr_notes_ql.py [--dry]
判法和 book_check.py 第 3 条一样：连续 6 个拉丁词在乾隆本里有、这一册定稿里没有。只改 notes 的 readings、why 和 translit_doubts 的 why。
原稿第一次改时存进 run/<册>/before_notes_ql/；改的是注释，不动白话和逐词，不重跑检查。
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_build as BB  # noqa: E402
import book_check as BC  # noqa: E402
import ql_book as Q  # noqa: E402


def own_grams(ce):
    ws = [Q.nk(w) for vp in BB.verified(ce) for w, _ in BB.words(vp)]
    return {tuple(ws[i:i + 6]) for i in range(len(ws) - 5)}


def strip(s, qg, own, hits):
    def rep(m):
        w = m.group(0).split()
        if any(tuple(w[i:i + 6]) in qg and tuple(w[i:i + 6]) not in own for i in range(len(w) - 5)):
            hits.append(m.group(0))
            return "……"
        return m.group(0)
    return BC.RUN6.sub(rep, s)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    qg = BC.ql_grams()
    stat = Counter()
    for b in Q.books():
        ce = BB.GUANGLU.get(b, b)
        own = own_grams(ce)
        for f in sorted((Q.RUN / b / "out").glob("*.json")):
            text = f.read_text(encoding="utf-8")
            t = json.loads(text)
            hits = []
            for n in t.get("notes", []):
                if isinstance(n, dict):
                    n["readings"] = [strip(str(x), qg, own, hits) for x in n.get("readings", [])]
                    n["why"] = strip(str(n.get("why", "")), qg, own, hits)
            for d in t.get("translit_doubts", []):
                if isinstance(d, dict):
                    d["why"] = strip(str(d.get("why", "")), qg, own, hits)
            if not hits:
                continue
            stat["页"] += 1
            stat["处"] += len(hits)
            print(f"{Q.SHOW.get(b, b)} {f.stem}：" + "；".join(hits))
            if dry:
                continue
            bk = Q.RUN / b / "before_notes_ql" / f.name
            if not bk.exists():
                bk.parent.mkdir(exist_ok=True)
                bk.write_text(text, encoding="utf-8")
            f.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    print(("（只数没写）" if dry else "") + f"改了 {stat['页']} 页 {stat['处']} 处")


if __name__ == "__main__":
    main()
