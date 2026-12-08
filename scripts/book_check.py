"""成书发布前检查（v2_1.md 10.8 第 3 条：版权规矩交给脚本查；2026-12-08，做法 Claude 定）。

用法：python scripts/book_check.py      查 06_release_md/，出 06_release_md/发布检查报告.md；零条才放行
查四样：
  1. 广禄、李学智本的汉译和注释：成书里连续 8 个汉字相同的就报（先统一正体、去标点空白，和 tr_recheck 查照抄同一套）。
     只由日期用字组成的（萬曆三十五年三月、二十八日）不报；专名和常见官名称号先挖掉再比（「達爾漢巴圖魯貝勒說」照原文直译谁都这么写），
     挖掉以后剩下的连续 8 字相同才报（Claude 定）。逐词硬译那层一个词一个词单独比，不跨词连起来。
  2. 词典（胡增益《新满汉大词典》）例句的汉译：同样比法（释义是查词用的，逐词那层本来就照释义写）。
  3. 乾隆本原文只许在"乾隆本异文"那层：别的层（白话、注释、转写疑点）里连续 6 个拉丁词和乾隆本一样、这一册我们自己的转写里又没有的就报。
  4. 不许有图。
例外表 05_translation/glossary/book_check_exempt.json（制作人同意的）：日常说法、别的册碰巧和广禄本一样的、重翻后仍一字不差判定为独立直译的。
"""
import json
import re
import unicodedata
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tr_check import S2T  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BOOK = ROOT / "06_release_md"
N = 8
HAN = re.compile(r"[一-鿿]")
DATE_CH = set("〇零一二三四五六七八九十廿卅百元正閏年月日朔初旬天命聰崇德萬曆洪武永樂嘉靖隆慶甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥")
LAT = re.compile(r"[a-zūšž'][a-zūšžA-Z']*")
RUN6 = re.compile(r"(?:[a-zūšž'][a-zūšž']*\s+){5,}[a-zūšž'][a-zūšž']*")
EXEMPT = json.loads((ROOT / "05_translation" / "glossary" / "book_check_exempt.json").read_text(encoding="utf-8"))  # 制作人同意的例外
TITLES = ("貝勒", "臺吉", "台吉", "汗", "額駙", "巴圖魯", "扎爾固齊", "阿哥", "福晉", "牛錄", "額真", "固山", "甲喇", "備禦", "游擊", "遊擊",
          "參將", "副將", "總兵官", "都堂", "巡撫", "大臣", "貝子", "格格", "公主", "皇帝", "明國", "尼堪", "諸申", "蒙古", "朝鮮")


def han(s):
    return "".join(HAN.findall(S2T.convert(s)))


def shingles(s, n=N):
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def load_refs():
    import xmh_parse as X
    gl = set()
    for ln in (ROOT / "05_translation" / "guanglu3" / "pages.jsonl").read_text(encoding="utf-8").splitlines():
        p = json.loads(ln)
        gl |= shingles(han(str(p.get("zh", ""))))
        gl |= shingles(han(json.dumps(p.get("notes", ""), ensure_ascii=False)))
    dic = set()
    for ln in (ROOT / "05_translation" / "xmh" / "entries.jsonl").read_text(encoding="utf-8").splitlines():
        for ex in X.examples(json.loads(ln).get("raw", "")):
            dic |= shingles(han(re.split(r"[❶-❿]", ex["zh"])[0]))
    return gl, dic


def name_re():
    """专名：专名表、全书译文 names 报过的写法（括号里的另算一个），加常见官名称号。"""
    import ql_book as Q
    ns = set(json.loads((ROOT / "05_translation" / "glossary" / "names.json").read_text(encoding="utf-8")).values()) | set(TITLES)
    for b in Q.books():
        for f in (Q.RUN / b / "out").glob("*.json"):
            for n in json.loads(f.read_text(encoding="utf-8")).get("names", []):
                for x in re.split(r"[（）()、/，；\s]+", str(n.get("zh") or "")):
                    x = han(x)
                    if len(x) >= 2:
                        ns.add(x)
    return re.compile("|".join(sorted(map(re.escape, ns), key=len, reverse=True)))


def free_parts(h, nre):
    """挖掉专名后剩下的几段（专名当断开处），只留够 8 字的。"""
    return [x for x in nre.sub("|", h).split("|") if len(x) >= N]


def ql_grams():
    import ql_index as G
    toks = [t[0] for t in G.Qianlong().toks]
    return {tuple(toks[i:i + 6]) for i in range(len(toks) - 5)}


def pages(md):
    """按 ## 切页，每页再按 **层名** 切层。"""
    for blk in re.split(r"\n(?=## )", md):
        title = blk.split("\n", 1)[0].lstrip("# ").strip()
        layers, cur = defaultdict(list), "页头"
        for ln in blk.split("\n")[1:]:
            m = re.match(r"\*\*(.+?)\*\*", ln)
            if m:
                cur = m.group(1)
            if ln.startswith("<details>"):
                cur = "逐词硬译"
            layers[cur].append(ln)
        yield title, {k: "\n".join(v) for k, v in layers.items()}


def merged(h, found):
    """连着的几段 8 字并成最长的一段报。"""
    out, st, en = [], None, None
    for a in sorted(h.find(s) for s in found):
        if st is None or a > en:
            if st is not None:
                out.append(h[st:en])
            st, en = a, a + N
        else:
            en = max(en, a + N)
    out.append(h[st:en])
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    gl, dic = load_refs()
    qg = ql_grams()
    nre = name_re()
    hits = defaultdict(list)
    for f in sorted(BOOK.rglob("*.md")):
        if "_预览" in f.parts or f.name == "发布检查报告.md":
            continue
        md = unicodedata.normalize("NFC", f.read_text(encoding="utf-8"))  # ū 有拼合、预组两种写法，统一了再比
        name = str(f.relative_to(BOOK))
        if re.search(r"!\[|<img", md):
            hits["有图"].append(name)
        pg = list(pages(md))
        vol = re.sub(r"_\d+$", "", f.stem)  # 大册切成了几个文件（book_build.write_parts），按整册连着串
        parts = sorted(f.parent.glob(vol + "*.md"), key=lambda x: int(m.group(1)) if (m := re.search(r"_(\d+)$", x.stem)) else 1)
        parts = [x for x in parts if re.sub(r"_\d+$", "", x.stem) == vol]
        allpg = [q for x in parts for q in pages(unicodedata.normalize("NFC", x.read_text(encoding="utf-8")))] if len(parts) > 1 else pg
        own = set()  # 这一册我们自己的转写：转写层、逐词层各自全册连着串（一句话常跨页）
        for k in ("原档转写", "逐词硬译"):
            trans = [w for _, ly in allpg for w in LAT.findall(re.sub(r"<sup>\w</sup>|〔[^〕]*〕", " ", ly.get(k, "")).replace("\\", ""))]
            own |= {tuple(trans[i:i + 6]) for i in range(len(trans) - 5)}
        for title, ly in pg:
            for lname, txt in ly.items():
                if lname in ("原档转写", "乾隆本异文"):
                    continue
                units = re.findall(r"〔([^〕]*)〕", txt) if lname == "逐词硬译" else txt.split("\n")
                for h in (x for u in units for x in free_parts(han(u), nre)):
                    for kind, ref in (("广禄本汉译、注释", gl), ("词典例句", dic)):
                        found = [s for s in shingles(h) if s in ref and not set(s) <= DATE_CH]
                        if found:
                            base = "广禄本" if kind.startswith("广禄") else "词典例句"
                            ex = EXEMPT.get(base, []) + EXEMPT.get("重翻后仍同_" + base, [])
                            hits[kind] += [f"{name}｜{title}｜{lname}：「{b}」" for b in merged(h, found)
                                           if not any(b in e or e in b for e in ex)]
                if lname in ("白话", "注释", "转写疑点"):
                    for run in RUN6.findall(txt):
                        w = run.split()
                        if any(tuple(w[i:i + 6]) in qg and tuple(w[i:i + 6]) not in own for i in range(len(w) - 5)):
                            hits["乾隆本原文在异文层以外"].append(f"{name}｜{title}｜{lname}：{' '.join(w)}")
    kinds = ["广禄本汉译、注释", "词典例句", "乾隆本原文在异文层以外", "有图"]
    tot = sum(len(hits[k]) for k in kinds)
    rep = ["# 发布检查报告", "", f"共 {tot} 条" + ("，可以放行。" if tot == 0 else "，要一条条改掉才放行。"), ""]
    for k in kinds:
        rep += [f"## {k}（{len(hits[k])} 条）", ""] + ([f"* {x}" for x in hits[k]] or ["* 没有。"]) + [""]
    (BOOK / "发布检查报告.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("；".join(f"{k} {len(hits[k])}" for k in kinds), f"→ {BOOK / '发布检查报告.md'}")


if __name__ == "__main__":
    main()
