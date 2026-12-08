"""照专名表把译文里写法不对的专名直接换掉，不调模型（2026-12-07，制作人同意，做法 Claude 定）。

只换检查报"第 N 词 X 专名表写「甲」，译文报的是「乙」"的那几处，且只在下面几种情况换：
  * 乙不在 names_alias.json 的"留"里；
  * 乙不止一个字；
  * 甲乙至少重一个字（楚琥爾 → 楚虎爾），或者甲乙一个字不重、但制作人在 names_alias_pick 里看过（出现 3 处以上的）。
    一个字不重、又不到 3 处的不换，留给 Hydrogen。
换法：names 里那一项改成甲；逐词那层这个词的汉义里有乙就换成甲；白话里的乙全换成甲（白话里已有的甲先护住，免得"遵"→"遵化"变"遵化化"）。
换完重新检查，问题比原来少才收；原稿第一次换时存进 run/<册>/before_swap/。pages.jsonl 追加一行（"swap": true）。

用法：python scripts/tr_names_swap.py [--dry]（--dry 只数，不写）
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_names_alias as na  # noqa: E402
import tr_run as tr  # noqa: E402

RUN = tr.ROOT / "05_translation" / "run"


def swap_text(s, got, want):
    return want.join(part.replace(got, want) for part in s.split(want))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    alias = tr.tk.ALIAS
    allp = na.pairs()
    reviewed = {k for k, v in allp.items() if not set(k[1]) & set(k[2]) and len(v) >= 3}
    stat = Counter()
    for b in na.books():
        d = RUN / b
        if not (d / "pages.jsonl").exists():
            continue
        last = {}
        for ln in (d / "pages.jsonl").read_text(encoding="utf-8").splitlines():
            x = json.loads(ln)
            last[x["key"]] = x
        lines, touched = [], False
        for key, x in last.items():
            if x["pass"]:
                continue
            todo = []
            for p in x["problems"]:
                m = na.PAT.search(p["msg"]) if p["fail"] else None
                if not m:
                    continue
                k = (m[1], m[2], m[3])
                tok, want, got = k
                if tr.NAMES.get(tok) != want:
                    stat["不换：现在的专名表里没有这条"] += 1  # 检查结果是旧表出的（daise 换表后拿掉过）
                elif got in alias.get(tok, []) or len(got) < 2:
                    stat["不换：留或单字"] += 1
                elif set(want) & set(got) or k in reviewed:
                    todo.append(k)
                else:
                    stat["不换：不重字又不到 3 处"] += 1
            if not todo:
                continue
            out = d / "out" / f"{key}.json"
            old_text = out.read_text(encoding="utf-8")
            tr_ = json.loads(old_text)
            card = json.loads((d / "cards" / f"{key}.json").read_text(encoding="utf-8"))
            old_rep = tr.tk.check(card, tr_, tr.GLOSSARY, tr.NAMES)
            gl = tr_.get("gloss", [])
            for tok, want, got in todo:
                for n in tr_.get("names", []):
                    i = n.get("i")
                    if str(n.get("zh", "")).strip() == got and isinstance(i, int) and 0 <= i < len(gl) \
                            and gl[i].get("tok") == tok:
                        n["zh"] = want
                        if got in str(gl[i].get("zh", "")):
                            gl[i]["zh"] = swap_text(str(gl[i]["zh"]), got, want)
                tr_["baihua"] = swap_text(str(tr_.get("baihua", "")), got, want)
            new_rep = tr.tk.check(card, tr_, tr.GLOSSARY, tr.NAMES)
            of, nf = sum(p["fail"] for p in old_rep["problems"]), sum(p["fail"] for p in new_rep["problems"])
            if nf >= of:
                stat["换了不见少，不收"] += 1
                continue
            stat["收"] += 1
            stat["换完全过"] += new_rep["pass"]
            stat["换的处数"] += len(todo)
            if dry:
                continue
            before = d / "before_swap" / f"{key}.json"
            if not before.exists():
                before.parent.mkdir(exist_ok=True)
                before.write_text(old_text, encoding="utf-8")
            out.write_text(json.dumps(tr_, ensure_ascii=False, indent=1), encoding="utf-8")
            lines.append(json.dumps({**x, "pass": new_rep["pass"], "problems": new_rep["problems"],
                                     "wenyan": new_rep["wenyan_per100"], "swap": True}, ensure_ascii=False))
            touched = True
        if touched:
            with open(d / "pages.jsonl", "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            tr.report(b, tr.book_pages(b))
    print(("（只数没写）" if dry else "") + "，".join(f"{k} {v}" for k, v in stat.items()))


if __name__ == "__main__":
    main()
