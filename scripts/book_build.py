"""拼书：40 册四层对照本（v2_1.md 第 1 节交付物、6 节发布规范、10.8 段七；2026-12-08，做法 Claude 定）。

用法：python scripts/book_build.py [--book 張字 ...]     出 06_release_md/卷/NN_册.md（不给 --book 就全书）
每页一条，四层：
  1. 定位：1969 年版第几册第几页、原档册名、这一页白话里的日期和公历；荒字、昃字另写广禄本书页和原档叶码。
  2. 原档转写：只用我们自己的定稿转写（04_diff_and_qa/verified_translit/，final_text.py 出），不用广禄本的。
     B（和乾隆本不一样、两轮认得一样）、U（拿不准）的词后标 <sup>B</sup> <sup>U</sup>；整页乾隆本找不到的在页头注明。
     荒字、昃字是按广禄本书页翻的，拿译文逐词那层去和定稿逐词对齐，取对上的那一段。
  3. 乾隆本异文：只列改动（换了词、乾隆本没有、乾隆本多出），写法差别每册末尾一小节。38 册取 ql_book.py 出的 ql.jsonl；
     荒字、昃字拿定稿那一段重比（ql.jsonl 是拿广禄本转写比的）。
  4. 直译：白话（带公历，tr_dates.py 的 dates.jsonl）、逐词硬译（折叠）、注释；末尾标译文档次（检查过 / 存疑）。
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ql_book as Q  # noqa: E402
import tr_dates as TD  # noqa: E402

ROOT = Q.ROOT
OUT = ROOT / "06_release_md"
VT = ROOT / "04_diff_and_qa" / "verified_translit"
GUANGLU = {"huang": "荒字", "ze": "昃字"}
VAR_ROWS, DATE_ROWS, DOUBT_ROWS = [], [], []  # 全书附表的料：异文、日期、存疑页


def slug(h):
    """GitHub 标题锚点：小写，空格变 -，去掉标点。"""
    return re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-")


def ce_info():
    return {r["ce"]: r for r in csv.DictReader(open(ROOT / "01_data_prep" / "ce_list.csv", encoding="utf-8"))}


def vol_of():
    with open(ROOT / "01_data_prep" / "manifest.csv", encoding="utf-8-sig", newline="") as f:
        return {int(r["page_1969"]): int(r["vol"]) for r in csv.DictReader(f)}


def esc(s):
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", str(s))


def verified(ce):
    seq = ce_info()[ce]["seq"]
    f = VT / f"{int(seq):02d}_{ce}.jsonl"
    return [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines()]


def words(vp):
    return [(vp["text"][a:b], g) for a, b, g, _ in vp["spans"]]


def render(vp, lo=0, hi=None):
    """定稿转写一段（第 lo 到 hi 个词），B、U 词后标档次；涂改、旁补这些记号照原样。"""
    sp = vp["spans"]
    hi = len(sp) if hi is None else hi
    if lo >= hi:
        return ""
    t = vp["text"]
    a0, b0 = (0 if lo == 0 else sp[lo][0]), (len(t) if hi == len(sp) else sp[hi - 1][1])
    out, pos = [], a0
    for a, b, g, _ in sp[lo:hi]:
        out.append(esc(t[pos:a]) + esc(t[a:b]) + (f"<sup>{g}</sup>" if g in ("B", "U") else ""))
        pos = b
    out.append(esc(t[pos:b0]))
    return "".join(out).strip()


def grade_count(ws):
    c = Counter(g for _, g in ws)
    return " · ".join(f"{k} {c[k]}" for k in "SABCU" if c[k])


def last_check(b):
    f = Q.RUN / b / "pages.jsonl"
    out = {}
    for ln in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []):
        x = json.loads(ln)
        out[x["key"]] = x
    return out


def dates_of(b):
    out = defaultdict(list)
    f = Q.RUN / b / "dates.jsonl"
    for ln in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []):
        e = json.loads(ln)
        out[e["key"]].append(e)
    return out


def var_lines(var):
    L = []
    for op, g, q in var:
        if op == "sub":
            L.append(f"* 原档 `{g}` → 乾隆本作 `{q}`")
        elif op == "g_only":
            L.append(f"* 原档 `{g}`，乾隆本没有")
        elif op == "q_only":
            L.append(f"* 乾隆本多出 `{q}`")
    return L


def trans_layers(t, toks, dts, chk):
    """第 4 层：白话、逐词硬译（折叠）、注释、译文档次。toks = 逐词那层每个词要显示的转写（荒字、昃字换成定稿的词）。"""
    bh = TD.with_dates(str(t.get("baihua", "")), dts)
    gl = t.get("gloss", [])
    L = ["**白话**", "", esc(bh).replace("\n", "  \n"), "",
         "<details><summary>逐词硬译</summary>", "",
         " ".join(f"{esc(toks[k])}〔{esc(str(g.get('zh', '')).strip() or '？')}〕" for k, g in enumerate(gl)), "", "</details>", ""]
    notes = [n for n in t.get("notes", []) if isinstance(n, dict)]
    if notes:
        L += ["**注释**", ""] + [f"* {esc('；'.join(map(str, n.get('readings', []))))}：{esc(n.get('why', ''))}" for n in notes] + [""]
    doubts = [d for d in t.get("translit_doubts", []) if isinstance(d, dict)]
    if doubts:
        L += ["**转写疑点**（译者觉得转写可能认错的词）", ""] + [f"* 第 {d.get('i', 0) + 1} 词：{esc(d.get('why', ''))}" for d in doubts] + [""]
    bad = [p["msg"] for p in chk.get("problems", []) if p.get("fail")] if chk else []
    L += ["**译文档次**：" + ("存疑（自动检查没过：" + "；".join(esc(m) for m in bad) + "）" if bad else "检查过"), ""]
    return L, bool(bad)


def rec_page(ce, h, key, t, ds, chk):
    bh = str(t.get("baihua", ""))
    for e in ds:
        DATE_ROWS.append({"ce": ce, "h": h, "e": e, "after": re.split(r"[。！？\n]", bh[e["end"]:].lstrip("，。：、 "))[0][:40]})
    bad = [p["msg"] for p in (chk or {}).get("problems", []) if p.get("fail")]
    if bad:
        DOUBT_ROWS.append((ce, h, "；".join(bad)))


def spell_section(pairs):
    if not pairs:
        return []
    c = Counter(pairs)
    return ["## 附：写法差别", "",
            f"原档用老满文写，乾隆本改成了新满文的拼法。下面这些只是同一个词写法不同，不算乾隆本改了内容，正文各页不列。本册共 {len(pairs)} 处。", "",
            "最常见的十几种（原档 → 乾隆本，次数）：" + "；".join(f"`{a}` → `{q}` {n}" for (a, q), n in c.most_common(15)) + "。", ""]


def head(ce, st):
    i = ce_info()[ce]
    return [f"# 第 {int(i['seq'])} 册　{ce}", "",
            (f"千字文号 {ce}（乾隆编号）" if ce not in ("滿附一", "滿附二", "滿附三", "無號") else f"{ce}（乾隆没有编千字文号）")
            + f"，{i['reign']}朝，{i['paper']}，{i['script']}；所记年月：{i['dates']}。", "",
            f"本册 {st['pages']} 页：译了 {st['done']} 页，其中检查过 {st['done'] - st['doubt']}、存疑 {st['doubt']}；没认出来、没译的 {st['skip']} 页。"
            f"转写各档词数：{st['grades']}。", "",
            "四层怎么读、档次是什么意思，见全书目录页的凡例。", ""]


def build_orig(b):
    ce = b
    vol = vol_of()
    vps = verified(ce)
    chk, dts = last_check(b), dates_of(b)
    ql = {}
    if (Q.RUN / b / "ql.jsonl").exists():
        ql = {json.loads(ln)["key"]: json.loads(ln) for ln in (Q.RUN / b / "ql.jsonl").read_text(encoding="utf-8").splitlines()}
    body, spells, st = [], [], Counter()
    allw = []
    for vp in vps:
        key = f"p{vp['page']:04d}"
        f = Q.RUN / b / "out" / f"{key}.json"
        st["pages"] += 1
        body += [f"## 1969 年版第 {vp['page']} 页", ""]
        loc = f"**定位**：1969 年版第 {vol.get(vp['page'], '?')} 册第 {vp['page']} 页；原档《{ce}》"
        if not f.exists():
            st["skip"] += 1
            body += [loc + "。", "", "这一页没认出来（拿不准的词过半），没有转写和译文。" if vp.get("unread") else "这一页没有译文。", ""]
            continue
        t = json.loads(f.read_text(encoding="utf-8"))
        ws = words(vp)
        allw += ws
        ds = dts.get(key, [])
        body += [loc + ("；日期：" + "、".join(f"{esc(e['text'])}（{e['greg']}" + ("，年月按上文推算" if e["basis"] == "推算" else "") + "）" for e in ds) if ds else "") + "。", ""]
        h = f"1969 年版第 {vp['page']} 页"
        rec_page(ce, h, key, t, ds, chk.get(key))
        r = ql.get(key, {})
        qg = r.get("grade", "C")
        body += [f"**原档转写**（{grade_count(ws)}" + ("；这一页乾隆本里找不到" if qg == "C" else "") + "）", "", render(vp), ""]
        body += ["**乾隆本异文**", ""] + (["* 乾隆本里找不到这一段，没比。"] if qg == "C" else var_lines(r.get("var", [])) or ["* 没有改动。"]) + [""]
        if qg != "C":
            VAR_ROWS.extend([ce, vp["page"], *v] for v in r.get("var", []))
        gl = t.get("gloss", [])
        for k, v in r.get("q", {}).items():
            if v[0] in ("spell", "minor") and int(k) < len(gl):
                spells.append((Q.nk(gl[int(k)].get("tok", "")), " ".join(v[1:])))
        L, bad = trans_layers(t, [g.get("tok", "") for g in gl], ds, chk.get(key))
        body += L
        st["done"] += 1
        st["doubt"] += bad
    st["grades"] = grade_count(allw)
    return head(ce, st) + body + spell_section(spells), st


def build_guanglu(b):
    """荒字、昃字：译文按广禄本书页；转写层拿逐词那层和定稿逐词对齐，取对上的一段。"""
    import ql_fix as F
    import tr_run as rr
    import tr_sample as TS
    F._init()
    ce = GUANGLU[b]
    vol = vol_of()
    vps = verified(ce)
    flat = [(pi, si, Q.nk(w)) for pi, vp in enumerate(vps) for si, (w, _) in enumerate(words(vp))]
    fw = [x[2] for x in flat]
    grams = defaultdict(list)
    for j in range(len(fw) - 3):
        grams[tuple(fw[j:j + 4])].append(j)
    pages = rr.book_pages(b)
    faces = TS.faces_of(pages)
    chk, dts = last_check(b), dates_of(b)
    body, spells, st, allw, used = [], [], Counter(), [], set()
    for p in pages:
        key = p["key"]
        f = Q.RUN / b / "out" / f"{key}.json"
        st["pages"] += 1
        body += [f"## 广禄本书第 {p['book_page']} 页", ""]
        if not f.exists():
            st["skip"] += 1
            body += ["这一页没有译文。", ""]
            continue
        t = json.loads(f.read_text(encoding="utf-8"))
        gl = t.get("gloss", [])
        gw = [Q.nk(g.get("tok", "")) for g in gl]
        best = None
        votes = Counter(j - i for i in range(len(gw) - 3) for j in grams.get(tuple(gw[i:i + 4]), ()))
        if votes:  # 连续四个词当锚点投票，定这一页落在定稿哪里，再在那一小段里逐词对齐
            o = votes.most_common(1)[0][0]
            lo, hi = max(0, o - 150), o + len(gw) + 150
            sm = SequenceMatcher(None, gw, fw[lo:hi], autojunk=False)
            if sum(m.size for m in sm.get_matching_blocks()) >= 0.5 * len(gw):
                best = (lo, sm)
        toks = ["…"] * len(gl)
        segs = []
        if best:
            lo, sm = best
            js = []
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
                    for k in range(i2 - i1):
                        pi, si, _ = flat[lo + j1 + k]
                        toks[i1 + k] = words(vps[pi])[si][0]
                        js.append(lo + j1 + k)
            a, z = min(js), max(js) + 1
            for pi in sorted({flat[j][0] for j in range(a, z)}):
                sis = [flat[j][1] for j in range(a, z) if flat[j][0] == pi]
                segs.append((pi, min(sis), max(sis) + 1))
        p69 = [vps[pi]["page"] for pi, _, _ in segs]
        ds = dts.get(key, [])
        fs = faces.get(key, [])
        body += [f"**定位**：1969 年版第 {vol.get(p69[0], '?') if p69 else '?'} 册第 {'、'.join(map(str, p69)) or '?'} 页；原档《{ce}》"
                 + (f"叶 {'、'.join(fs)}" if fs else "") + f"；广禄、李学智《清太祖朝老满文原档》第 {p['vol']} 册书第 {p['book_page']} 页"
                 + ("；日期：" + "、".join(f"{esc(e['text'])}（{e['greg']}" + ("，年月按上文推算" if e["basis"] == "推算" else "") + "）" for e in ds) if ds else "") + "。", ""]
        rec_page(ce, f"广禄本书第 {p['book_page']} 页", key, t, ds, chk.get(key))
        if not segs:
            body += ["**原档转写**", "", "（定稿转写里没对上这一页，转写从缺。）", "", "**乾隆本异文**", "", "* 没比。", ""]
        else:
            ws = [w for pi, a, z in segs for w in words(vps[pi])[a:z]]
            allw += ws
            used |= {(pi, si) for pi, a, z in segs for si in range(a, z)}
            text = " ".join(w for w, _ in ws)
            seq, ops, qg = F.compare(text)
            var, run = [], None
            for op, gi, qw in ops + [("same", [], [])]:
                if op in ("sub", "g_only", "q_only"):
                    run = run or [[], []]
                    run[0] += [seq[k]["w"] for k in gi]
                    run[1] += qw
                    continue
                if run:
                    g, q = " ".join(run[0]), " ".join(run[1])
                    var.append(["sub" if g and q else "g_only" if g else "q_only", g, q])
                    run = None
                if op in ("spell", "minor"):
                    spells.append((" ".join(Q.nk(seq[k]["w"]) for k in gi), " ".join(qw)))
            parts = [(f"1969 年版第 {vps[pi]['page']} 页：" if len(segs) > 1 else "") + render(vps[pi], a, z) for pi, a, z in segs]
            body += [f"**原档转写**（{grade_count(ws)}" + ("；这一段乾隆本里找不到" if qg == "C" else "") + "）", ""]
            body += ["  \n".join(parts), ""]
            body += ["**乾隆本异文**", ""] + (["* 乾隆本里找不到这一段，没比。"] if qg == "C" else var_lines(var) or ["* 没有改动。"]) + [""]
            if qg != "C":
                VAR_ROWS.extend([ce, f"书{p['book_page']}（1969 年版 {'、'.join(map(str, p69))}）", *v] for v in var)
        L, bad = trans_layers(t, toks, ds, chk.get(key))
        body += L
        st["done"] += 1
        st["doubt"] += bad
    miss = sum(len(vp["spans"]) for vp in vps) - len(used)
    st["miss_pages"] = {vp["page"]: n for pi, vp in enumerate(vps)
                        if (n := sum(1 for si in range(len(vp["spans"])) if (pi, si) not in used)) >= 10}
    st["grades"] = grade_count(allw)
    st["miss_words"] = miss
    return head(ce, st) + body + spell_section(spells), st


def build(b):
    L, st = build_guanglu(b) if b in GUANGLU else build_orig(b)
    ce = GUANGLU.get(b, b)
    seq = int(ce_info()[ce]["seq"])
    (OUT / "卷").mkdir(parents=True, exist_ok=True)
    name = f"{seq:02d}_{ce}"
    for x in (OUT / "卷").glob(f"{name}_*.md"):
        x.unlink()
    f = OUT / "卷" / f"{name}.md"
    write_parts(name, ce, seq, L)
    print(f"{f.name}：{st['pages']} 页，译 {st['done']}、存疑 {st['doubt']}、没译 {st['skip']}"
          + (f"；定稿里没对上译文的词 {st['miss_words']}，十个词以上的页 {st['miss_pages']}" if "miss_words" in st else ""), flush=True)
    return ce, st


PART_LIMIT = 700_000  # GitHub 网页 0.7MB 的册能显示、2MB 的显示不了（2026-12-08 看的），超过的按页切成几个文件（Claude 定）
PARTS = {}  # (册, 标题锚点) → 文件名，extras 时从磁盘上的卷文件读


def write_parts(name, ce, seq, L):
    cuts = [i for i, ln in enumerate(L) if ln.startswith("## ")]
    if not cuts or len("\n".join(L).encode("utf-8")) <= PART_LIMIT:
        (OUT / "卷" / f"{name}.md").write_text("\n".join(L) + "\n", encoding="utf-8")
        return
    chunks = [L[a:z] for a, z in zip(cuts, cuts[1:] + [len(L)])]
    groups, cur, size = [], [], 0
    for c in chunks:
        n = len("\n".join(c).encode("utf-8"))
        if cur and size + n > PART_LIMIT:
            groups.append(cur)
            cur, size = [], 0
        cur.append(c)
        size += n
    groups.append(cur)
    files = [f"{name}.md"] + [f"{name}_{k}.md" for k in range(2, len(groups) + 1)]
    span = lambda g: f"{g[0][0][3:]} 到 {g[-1][0][3:]}" if len(g) > 1 else g[0][0][3:]
    nav = (f"本册太大，网页显示不了，按页切成 {len(groups)} 个文件："
           + "；".join(f"[第 {k} 部分]({fn})（{span(g)}）" for k, (fn, g) in enumerate(zip(files, groups), 1)) + "。")
    for k, (fn, g) in enumerate(zip(files, groups), 1):
        top = L[:cuts[0]] if k == 1 else [f"# 第 {seq} 册　{ce}（第 {k} 部分）", ""]
        body = [ln for c in g for ln in c]
        (OUT / "卷" / fn).write_text("\n".join(top + [nav, ""] + body + ["", nav]) + "\n", encoding="utf-8")


def load_parts():
    PARTS.clear()
    for f in (OUT / "卷").glob("*.md"):
        ce = re.match(r"\d+_(.+?)(?:_\d+)?$", f.stem).group(1)
        for ln in f.read_text(encoding="utf-8").splitlines():
            if ln.startswith("## "):
                PARTS.setdefault((ce, slug(ln[3:])), f.name)


def link(ce, h):
    s = slug(h)
    return "卷/" + PARTS.get((ce, s), f"{int(ce_info()[ce]['seq']):02d}_{ce}.md") + "#" + s


FANLI = """## 凡例

### 这是什么

台北故宫藏《满文原档》（1969 年影印本题《旧满洲档》）40 册的拉丁转写和白话直译。转写是识别模型从原档影印本上认的，译文是大模型（Gemini Hydrogen，带词典查词卡）逐页初译、过了自动检查的。**没有会满文的人逐条审过，是 AI 辅助的直译初稿，不是定本。** 每条都标了可信度，用之前请看档次。

### 每页四层

1. **定位**：1969 年影印本第几册第几页、原档哪一册；这一页记的日期和换算的公历。荒字、昃字两册按广禄、李学智本的书页编排（这两册是照那部书的转写翻的），同时写明落在 1969 年版哪几页、原档哪几叶。
2. **原档转写**：小写穆麟德写法。括号里是这一段各档词数。
3. **乾隆本异文**：拿乾隆朝重抄的《满文老档》逐词比出来的改动：换了词、乾隆本删掉的、乾隆本多出来的。只是拼法不同（老满文改新满文）的不在正文列，每册末尾一小节说明。异文是脚本比出来的，没经人核，页头页尾常有对齐不准带出来的杂条。
4. **直译**：白话（日期后面括号里是公历）、逐词硬译（点开看，每个满文词后面〔〕里是汉义）、注释（拿不准的读法挑了哪种、为什么）、转写疑点（译者觉得识别可能认错的词）。末尾是译文档次。

### 转写的档次（标到每个词）

* `S`：和广禄、李学智本一样（只有荒字、昃字）。
* `A`：和乾隆本一样，或照乾隆本改了只差圈点、一两个字母的。
* `B`：和乾隆本不一样，但两轮识别认得一样，多半是原档真和乾隆本不同。
* `C`：这一页乾隆本里找不到，两轮识别认得一样。
* `U`：拿不准，两轮识别不一样，乾隆本也帮不上。

正文里只在 B、U 的词后面标出（词<sup>B</sup>、词<sup>U</sup>），没标的是 S、A 或 C；整页乾隆本找不到的，页头写明。荒字、昃字两册 70 面量过：A 对 97.6%、B 81.8%、C 95.0%、U 22.8%；别的册比这两册潦草，多半更低。

### 译文的档次

* **检查过**：过了自动检查（漏译、专名照表、干支、红线词等，见项目的 `translation_flow.md` 5.2）。
* **存疑**：退回重译过还没过，后面写着哪条没过。

### 转写里的记号

* `[DEL: …]`：原档上涂掉了、但还认得出的字；`[DEL]` 涂掉认不出。
* `[INSERT: …]`：行间旁补的字。
* `[UNCLEAR]`：残缺、褪色，看不清。
* `○`：原档一条记事开头的圈。

### 来源和致谢

* 原档影印：台北故宫博物院《旧满洲档》（1969）。不附图，读者凭 1969 年版页码自己核。
* 乾隆本转写据 Manchu Studies Group 的 MANROTO（乾隆本《满文老档》全文转写）。
* 识别训练和荒字、昃字两册参考了广禄、李学智《清太祖朝老满文原档》（1970、1971）；本书只发我们自己认的转写，不发那部书的转写和汉译。
* 查词用胡增益《新满汉大词典》。公历换算用 lunar-python（1645 年以前按大统历）。
"""


def extras(stats):
    load_parts()
    rows = []
    tot = Counter()
    for ce, st in stats:
        f = f"卷/{int(ce_info()[ce]['seq']):02d}_{ce}.md"
        i = ce_info()[ce]
        rows.append(f"| {int(i['seq'])} | [{ce}]({f}) | {i['reign']} | {i['dates']} | {st['pages']} | {st['done']} | {st['doubt']} | {st['skip']} |")
        for k in ("pages", "done", "doubt", "skip"):
            tot[k] += st[k]
    idx = ["# 《满文原档》转写与白话直译（AI 辅助初稿）", "",
           f"40 册，{tot['pages']} 页：译了 {tot['done']} 页，其中存疑 {tot['doubt']} 页；没认出来、没译的 {tot['skip']} 页。", "",
           "附：[全书时间线](时间线.md)　[乾隆本异文总表](乾隆本异文总表.md)　[已知问题](已知问题.md)", "",
           "| 册 | 千字文号 | 朝 | 所记年月 | 页 | 译了 | 存疑 | 没译 |", "| --: | :-- | :-- | :-- | --: | --: | --: | --: |", *rows, "", FANLI]
    (OUT / "README.md").write_text("\n".join(idx) + "\n", encoding="utf-8")

    def gkey(r):
        m = re.match(r"(\d+)年(\d+)月(\d+)日", r["e"]["greg"])
        return tuple(map(int, m.groups())) if m else (9999, 0, 0)
    tl = ["# 全书时间线", "", "白话里写了日期、换算出公历的记事，按公历排。年月是按上文推算的标“推算”。同一天在几册里重复记的都列。", ""]
    year = None
    for r in sorted(DATE_ROWS, key=lambda r: (gkey(r), int(ce_info()[r["ce"]]["seq"]))):
        y = gkey(r)[0]
        if y != year:
            year = y
            tl += ["", f"## {y} 年", "", "| 公历 | 原档日期 | 在哪 | 记事开头 |", "| :-- | :-- | :-- | :-- |"]
        e = r["e"]
        tl.append(f"| {e['greg']}{'（推算）' if e['basis'] == '推算' else ''} | {esc(e['text'])} | [{r['ce']} {r['h']}]({link(r['ce'], r['h'])}) | {esc(r['after'])} |")
    (OUT / "时间线.md").write_text("\n".join(tl) + "\n", encoding="utf-8")

    with open(OUT / "乾隆本异文总表.csv", "w", encoding="utf-8-sig", newline="") as fo:
        w = csv.writer(fo)
        w.writerow(["册", "页", "类别", "原档", "乾隆本"])
        kind = {"sub": "换了词", "g_only": "乾隆本没有", "q_only": "乾隆本多出"}
        for ce, pg, op, g, q in VAR_ROWS:
            w.writerow([ce, pg, kind[op], g, q])
    c = Counter((r[0], r[2]) for r in VAR_ROWS)
    vt = ["# 乾隆本异文总表", "", f"原档和乾隆本《满文老档》逐词比出的改动共 {len(VAR_ROWS)} 条（只收改动，拼法不同的不收），逐条在 [乾隆本异文总表.csv](乾隆本异文总表.csv)。"
          "脚本比出、没经人核，页头页尾常有对齐带出来的杂条。乾隆本转写据 Manchu Studies Group。", "",
          "| 册 | 换了词 | 乾隆本没有 | 乾隆本多出 |", "| :-- | --: | --: | --: |"]
    for ce, _ in stats:
        vt.append(f"| {ce} | {c[(ce, 'sub')]} | {c[(ce, 'g_only')]} | {c[(ce, 'q_only')]} |")
    (OUT / "乾隆本异文总表.md").write_text("\n".join(vt) + "\n", encoding="utf-8")

    ki = ["# 已知问题", "",
          "* **没经人审**：转写和译文都是 AI 做的，没有会满文的人逐条核过。",
          "* **转写档次**：U 是拿不准的词，全书约 9.4%；最差的几册是滿附三（27%）、洪字（23%）、無號（22%）、滿附二（19%）、黃字（14%）。"
          "滿附三是天聰九年档，乾隆没有重抄，七成多的词是 C 档（没有乾隆本可对，全靠两轮识别认得一样）。",
          "* **没认出来的页**：一页里 U 过半的整页没交翻译，各册页头和下表写了数。",
          "* **荒字 1969 年版第 94 页**：定稿转写八百多个词里 779 个是 U，没对上译文，那几页的转写层只有对上的部分。",
          "* **日期**：公历用 lunar-python 换算（大统历），和中研院两千年中西历转换抽 20 条全一致。萬曆三十七年正月有一说差一天（中研院和本库给 1609-02-04，"
          "刘玉棟的大统历朔日表和《國榷》作甲申朔、应是 02-05），这个月的日子存疑。没把握的日期没注公历（全书 128 处）。",
          "* **乾隆本异文**：脚本逐词比出，页头页尾常有对齐不准带出的杂条。",
          "* **专名**：按专名表和乾隆本写法统一过，还有译法不一的（多是同写的不同人地），出现少的专名没逐个考。", "",
          "## 存疑页", "", "| 册 | 页 | 没过的检查 |", "| :-- | :-- | :-- |"]
    ki += [f"| {ce} | [{h}]({link(ce, h)}) | {esc(m)} |" for ce, h, m in DOUBT_ROWS]
    (OUT / "已知问题.md").write_text("\n".join(ki) + "\n", encoding="utf-8")
    print(f"README、时间线 {len(DATE_ROWS)} 条、异文 {len(VAR_ROWS)} 条、存疑页 {len(DOUBT_ROWS)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", nargs="*", default=[])
    a = ap.parse_args()
    back = {v: k for k, v in GUANGLU.items()}
    todo = [back.get(x, x) for x in a.book] or Q.books()
    stats = [build(b) for b in todo]
    if not a.book:
        extras(stats)
