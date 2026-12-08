"""拼《荒字档》试读样章（v2_1.md 第 9 节第 7 天，四层对照，见 v2_1.md 第 1 节"交付物"）。

用法：python scripts/tr_sample.py [--book huang] [--pages 24-33]
  不给 --pages 就拼整册已经翻好的页。出 05_translation/run/<book>/样章.md（不进 git：转写和广禄本记号在版权期，只本机看）。
四层：
  1. 定位：广禄本书页、原档叶面（按书上的叶码记号推）、1969 版页码（和训练配图同一套规则，见 guanglu_gold.side_page）、书上的年月记号。公历还没做。
  2. 原档转写：广禄本拉丁转写（叶码、涂改记号照书上）。
  3. 乾隆本异文：识别线第 3 天的异文清单（04_diff_and_qa/diff_reports/guanglu_vs_qianlong/异文清单.csv，只读，制作人
     2026-11-30 准许拼样章时读）。每页只列改动和涂掉的字；拼法、连写分写这类写法差别正文不列，整册在书末用一小节说明（制作人 2026-12-01 说）。
  4. 直译：Hydrogen 的逐词硬译、白话、注释（05_translation/run/<book>/out/）。
"""
import argparse
import csv
import functools
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guanglu_gold as gg  # noqa: E402
import tr_card as tc  # noqa: E402
import tr_run as rr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DIFF = ROOT / "04_diff_and_qa" / "diff_reports" / "guanglu_vs_qianlong" / "异文清单.csv"
SHOW = ("改动", "涂掉的字·没收", "涂掉的字·收了")
DATE = re.compile(r"[（(][^）)]*(年|月)[^）)]*[）)]")


def face_1969(face, book):
    return gg.side_page(1 if book == "huang" else 2, face, {1: 0, 2: 294}, blank_pages())


@functools.cache
def blank_pages():
    with open(ROOT / "01_data_prep/manifest.csv", encoding="utf-8-sig", newline="") as f:
        return {int(r["page_1969"]): r["blank"] != "0" for r in csv.DictReader(f)}


def faces_of(pages):
    """按书上的叶码记号（20b/21a = 前面是 20b、后面是 21a）推每页落在原档哪几面。"""
    out, cur = {}, None
    for p in pages:
        fs = []
        marks = [w["leaf"] for ln in p["lines"] for w in ln if "leaf" in w]
        if marks and "/" in marks[0]:
            left = marks[0].split("/")[0]
            fs.append(cur or left)
        elif cur:
            fs.append(cur)
        for mk in marks:
            if "/" in mk:
                cur = re.sub(r"[(（].*", "", mk.split("/")[1])
                fs.append(cur)
        out[p["key"]] = list(dict.fromkeys(f for f in fs if f))
    return out


def gloss_lines(p, tr_):
    """把逐词那层按书上的行排回去：每个满文词后面跟〔汉义〕，叶码、记号照排。"""
    gl = {g.get("i"): g for g in tr_.get("gloss", []) if isinstance(g, dict)}
    i, out = 0, []
    for ln in p["lines"]:
        parts = []
        for w in ln:
            if "leaf" in w:
                parts.append(f"‖{w['leaf']}‖")
            elif "mark" in w:
                parts.append(w["mark"])
            else:
                zs = []
                for _ in tc.read_page(w["m"]):
                    zs.append(str(gl.get(i, {}).get("zh", "")).strip() or "？")
                    i += 1
                parts.append(f"{w['m']}〔{'／'.join(zs)}〕{w['p']}")
        out.append(" ".join(parts))
    return out


def text_lines(p):
    return [" ".join(f"‖{w['leaf']}‖" if "leaf" in w else w["mark"] if "mark" in w else w["m"] + w["p"] for w in ln)
            for ln in p["lines"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", default="huang", choices=rr.BOOKS)
    ap.add_argument("--pages", default="")
    a = ap.parse_args()
    d = ROOT / "05_translation" / "run" / a.book
    pages = rr.book_pages(a.book)
    faces = faces_of(pages)
    if a.pages:
        lo, hi = map(int, a.pages.split("-"))
        pages = [p for p in pages if lo <= p["book_page"] <= hi]
    diffs = defaultdict(list)
    for r in csv.DictReader(open(DIFF, encoding="utf-8-sig")):
        if r["档册"] == rr.NAME[a.book]:
            diffs[int(r["广禄书页"])].append(r)
    done = [p for p in pages if (d / "out" / f"{p['key']}.json").exists()]
    checks = {}
    if (d / "pages.jsonl").exists():
        for ln in (d / "pages.jsonl").read_text(encoding="utf-8").splitlines():
            x = json.loads(ln)
            checks[x["key"]] = x  # 后一行为准
    L = [f"# 《{rr.NAME[a.book]}档》试读样章", "",
         "> 四层对照：定位、原档转写、乾隆本异文、直译。转写和年月记号是广禄、李学智本的，直译是 Gemini Hydrogen 带查词卡初译、"
         "过了自动检查，**没经人工审**；乾隆本异文是脚本比出来的，每页只列改动，只是写法不同的见书末\"写法差别\"一节。只本机看，不发布。", "",
         f"共 {len(done)} 页（书第 {done[0]['book_page']}–{done[-1]['book_page']} 页）。‖20b/21a‖ 是原档叶码：前面是 20b 面，后面是 21a 面。"
         if done else "还没有翻好的页。", ""]
    spells = []
    for p in done:
        tr_ = json.loads((d / "out" / f"{p['key']}.json").read_text(encoding="utf-8"))
        fs = faces[p["key"]]
        p69 = [face_1969(f, a.book) for f in fs]
        loc = "、".join(("昃字 " + f[1:] if f.startswith("B") and a.book == "huang" else f)
                        + (f"（1969 版第 {n} 页）" if n else "（别册插页，不在 1969 版这一册）") for f, n in zip(fs, p69))
        dates = [w["mark"] for ln in p["lines"] for w in ln if "mark" in w and DATE.fullmatch(w["mark"])]
        L += [f"## 书第 {p['book_page']} 页", "", f"**定位**：广禄本第 {p['vol']} 册书第 {p['book_page']} 页；原档《{rr.NAME[a.book]}》{loc or '（叶码不明）'}"
              + (f"；书上的年月：{'、'.join(dates)}" if dates else "") + "。", "", "**原档转写**", ""]
        L += ["    " + x for x in text_lines(p)] + ["", "**乾隆本异文**", ""]
        rs = diffs.get(p["book_page"], [])
        show = [r for r in rs if r["差别"] in SHOW]
        spells += [r for r in rs if r["差别"] == "写法差别"]
        L += [f"* 第 {r['广禄行']} 行（{r['面']} 面）：原档 `{r['广禄本'] or '—'}` → 乾隆本作 `{r['乾隆本'] or '—'}`（{r['差别']}·{r['细类']}）"
              + (f"；{r['备注']}" if r["备注"] else "") for r in show] or ["* 没有改动和涂掉的字。"]
        L += ["", "**逐词硬译**", ""] + ["    " + x for x in gloss_lines(p, tr_)]
        L += ["", "**白话**", "", str(tr_.get("baihua", "")), ""]
        bad = [q["msg"] for q in checks.get(p["key"], {}).get("problems", []) if q["fail"]]
        if bad:
            L += ["**自动检查没过（退回重做过一次，按 5.2 算存疑）**", ""] + [f"* {m}" for m in bad] + [""]
        notes = [n for n in tr_.get("notes", []) if isinstance(n, dict)]
        if notes:
            L += ["**注释**", ""] + [f"* {'；'.join(map(str, n.get('readings', [])))}：{n.get('why', '')}" for n in notes] + [""]
    L += spell_section(spells)
    (d / "样章.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(d / "样章.md", len(done), "页")


def spell_section(rs):
    """书末一小节：写法差别只说规则、总数和最常见的几种，不逐条列（制作人 2026-12-01 说拼写只占一小节）。"""
    if not rs:
        return []
    kinds = Counter(r["细类"] for r in rs)
    pairs = Counter((r["广禄本"], r["乾隆本"]) for r in rs if r["广禄本"] and r["乾隆本"])
    return ["## 附：写法差别", "",
            f"原档用老满文写，乾隆本改成了新满文的拼法。下面这些只是同一个词写法不同，不算乾隆本改了内容，正文各页不列。本册共 {len(rs)} 处："
            + "，".join(f"{k} {v}" for k, v in kinds.most_common()) + "。", "",
            "最常见的几种（原档 → 乾隆本，次数）：" + "；".join(f"{a} → {b} {n}" for (a, b), n in pairs.most_common(12)) + "。", ""]


if __name__ == "__main__":
    main()
