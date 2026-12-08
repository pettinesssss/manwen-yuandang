"""把 GPT 转出的《新满汉大词典》逐页文字拆成词条库，并出检查报告。

输入：05_translation/xmh/ocr/pNNNN.md（或命令行给的目录）
输出：同目录上一层的 entries.jsonl、check_report.md
用法：python scripts/xmh_parse.py [输入目录]
"""
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANROTO = ROOT / "00_raw_sources" / "MANROTO.txt"

# 词典写法 → 穆麟德（书前第 6 页对照表）。gg、kk 前面是 n 时是 ng+g、ng+k，不换。
_MAP = {"zhy": "jy", "chy": "c'y", "zh": "j", "ch": "c", "sh": "š", "uu": "ū",
        "kk": "k'", "gg": "g'", "hh": "h'", "rr": "ž", "c": "ts'", "z": "dz"}
_RX = re.compile(r"(?<!n)gg|(?<!n)kk|zhy|chy|zh|ch|sh|uu|hh|rr|c|z")


def to_mollendorff(s):
    s = s.replace("s'h", "\x00")  # s'h 是 s+h，不是 š
    s = _RX.sub(lambda m: _MAP[m.group(0)], s)
    return unicodedata.normalize("NFC", s.replace("\x00", "sh"))


LAT = re.compile(r"[a-z']")
CJK = re.compile(r"[㐀-鿿豈-﫿]")
MAIN_SENSE = "❶❷❸❹❺❻❼❽❾❿"
SUB_SENSE = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
SRC = re.compile(r"《\s*(\d*)\s*[·・]?\s*([^》]*)》")
# 例句出处代号（书前 PDF 第 7–8 页"乙类"，Claude 对过原图）。认错的简称按编号改回来。
SOURCES = dict(enumerate(
    "实满上川氏祭蒙辽异尼聊三厢浒金古韵诗重醉牍雅启接虚指歌百要成乞语教易老菜呻庸格素兵菩弥刚新角问档碑其纪", 1))
SOURCE_NUM = {v: k for k, v in SOURCES.items()}
src_fixes = []


def clean_page(text):
    body, _, notes = text.partition("### 说明")
    lines = []
    for ln in body.splitlines():
        ln = ln.rstrip()
        if not ln or ln.startswith("```") or ln.startswith("### "):
            continue
        lines.append(ln)
    return lines, notes.strip()


def join(a, b):
    if a.endswith("-") and b[:1].islower():
        return a[:-1] + b, True
    sep = " " if (LAT.search(a[-1:] or "") or a[-1:] in ".,;:)") and LAT.search(b[:1] or "") else ""
    return a + sep + b, False


# 词典的写法只用 ASCII 字母和撇号。GPT 偶尔写进附加符号（menggün）、俄文形近字母（forgoshorо），
# 或把旁边的满文认成别的文字（gირatungga）。前两种换回 ASCII，后一种换成 〔?〕。
_HOMO = str.maketrans("аеоуитлсрнкмхвАЕОТМНКРСХøʒı", "aeouitlcpnkmxvAEOTMHKPCXuzi")
_ALIEN = "԰-֏؀-ۿऀ-෿฀-๿Ⴀ-ჿ"
_LATTOK = re.compile(f"[A-Za-z'À-ÖØ-öø-ɏḀ-ỿЀ-ӿﬀ-ﬆ{_ALIEN}]+")
latin_fixes, alien_hits = Counter(), []


def fix_latin(text, page=None):
    def one(m):
        w = m.group()
        if w.isascii() or not re.search(r"[A-Za-z]", w):
            return w
        v = "".join(c for c in unicodedata.normalize("NFD", unicodedata.normalize("NFKC", w))
                    if unicodedata.category(c) != "Mn").translate(_HOMO)
        v = re.sub(f"[{_ALIEN}]+", "〔?〕", v)
        if "〔?〕" in v:
            alien_hits.append((page, w))
        latin_fixes[f"{w}→{v}"] += 1
        return v
    return _LATTOK.sub(one, text)


# 词头前的杂符号（\*、* 、-、〔?*〕）；加粗被拆成两段（**aha**^1**,-si**）；^2 后多个点
_HEAD_JUNK = re.compile(r"^(?:\\|〔\?\*〕|[-*·]\s*)+(?=\*\*)")
_HEAD_SPLIT = re.compile(r"^\*\*(.+?)\*\*(\^\d)?([,，]?)\*\*(.+?)\*\*")
POS_LABELS = set()  # main() 从全书 [..] 里收集，用来认 〔名〕 这种括号写错的词类


def parse_head(text):
    text = _HEAD_SPLIT.sub(lambda m: f"**{m[1]}{',' if m[3] or m[4][0] in ',，' else ' '}{m[4].lstrip(',，')}**{m[2] or ''}",
                           _HEAD_JUNK.sub("", text))
    m = re.match(r"\*\*(.+?)\*\*(\^\d)?\.?\s*(.*)", text)
    if not m:
        return None, None, [], "", text
    head, hom, rest = m.group(1).strip(), m.group(2), m.group(3)
    fm = re.match(r"((?:\s*,\s*[^\s,\[〔]+)+)\s*(.*)", rest)  # 词头外面还跟着变化形式：**bambi**^2,**~ngka**,~bandara
    if fm:
        head, rest = head + fm.group(1).replace("*", ""), fm.group(2)
    forms = [f.strip() for f in head.split(",")]
    rest = re.sub(r"^(?:〔\?[^〕]{0,2}〕|[.·])\s*(?=[\[〔])", "", rest)  # 词头和词类之间的杂点：**genggen** . [形]
    pm = re.match(r"\[([^\]]+)\]\s*(.*)", rest) or re.match(r"〔([^〕?]+)〕\s*(.*)", rest)
    pos, rest = (pm.group(1), pm.group(2)) if pm and (rest[0] == "[" or pm.group(1) in POS_LABELS) else ("", rest)
    return forms[0], int(hom[1:]) if hom else None, forms[1:], pos, rest


def split_senses(rest, marks):
    parts = re.split(f"([{marks}])", rest)
    if len(parts) == 1:
        return [{"n": 0, "text": rest.strip()}]
    out = [] if not parts[0].strip() else [{"n": 0, "text": parts[0].strip()}]
    for i in range(1, len(parts), 2):
        out.append({"n": marks.index(parts[i]) + 1, "text": parts[i + 1].strip()})
    return out


STOP = set("：:。，、；？！”“〕〔（）《》◇")


def examples(text):
    """切出带出处的例句：拉丁句子 + 《NN·X》 + 汉译（到下一句例句的满文开头为止）。"""
    found = []
    for m in SRC.finditer(text):
        k = m.start()
        while k > 0:
            c = text[k - 1]
            if c == "〕":  # 跳过夹在满文里的拿不准标记 〔?x〕、〔?zhakade〕（整词拿不准）
                j = text.rfind("〔", 0, k - 1)
                if j >= 0 and text[j + 1:j + 2] == "?" and k - j <= 40 and not CJK.search(text[j:k]):
                    k = j
                    continue
            if CJK.search(c) or c in STOP:
                break
            k -= 1
        while k < m.start() and not LAT.search(text[k]):
            k += 1
        found.append((k, m))
    exs = []
    for i, (k, m) in enumerate(found):
        mnc = text[k:m.start()].strip()
        end = found[i + 1][0] if i + 1 < len(found) else len(text)
        if mnc and LAT.search(mnc):
            num, ab = m.group(1), m.group(2).strip()
            n = int(num) if num else SOURCE_NUM.get(ab)
            alt = SOURCE_NUM.get(ab)
            if num and alt and alt != n and len(str(alt)) == len(num) and                     sum(x != y for x, y in zip(str(alt), num)) == 1:
                n = alt  # 字是合法代号、编号只差一位：书上印错了编号（如《47·档》实为 48），信字
            fixed = SOURCES.get(n, ab)
            if fixed != ab or (num and n != int(num)):
                src_fixes.append(f"《{num}·{ab}》→《{n}·{fixed}》")
            exs.append({"mnc_raw": mnc, "mnc": to_mollendorff(mnc), "src": f"{n or ''}·{fixed}", "src_no": n,
                        "zh": text[m.end():end].strip()})
    return exs


def load_manroto_vocab():
    if not MANROTO.exists():
        return set()
    vocab = set()
    for ln in MANROTO.read_text(encoding="latin-1").splitlines():
        ln = ln.split(" ", 1)[-1] if re.match(r"^\d{9}", ln) else ln
        ln = ln.replace('U"', "ū").replace('S"', "š").replace('Z"', "ž").lower()
        vocab.update(w for w in re.findall(r"[a-zūšž']+", ln) if len(w) > 1)
    return vocab


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "05_translation" / "xmh" / "ocr"
    # 只拆正文页（PDF 124–1016）；出处代号表、附录二另行处理
    files = sorted(f for f in src.glob("*p[0-9][0-9][0-9][0-9].md")
                   if 124 <= int(re.search(r"p(\d{4})", f.name).group(1)) <= 1016 or "gpt_" in f.name)
    entries, notes, page_flags, joins = [], {}, Counter(), []
    cur, parent = None, None
    for f in files:
        page = int(re.search(r"p(\d{4})", f.name).group(1))
        lines, nt = clean_page(f.read_text(encoding="utf-8"))
        if nt and nt != "无":
            notes[page] = nt
        page_flags[page] = sum(ln.count("〔?") for ln in lines)
        for ln in lines:
            m = re.match(r"^([MS])\|\s*(.*)", ln)
            if m:
                cur = {"page": page, "kind": m.group(1), "raw": m.group(2)}
                entries.append(cur)
            elif cur is not None:
                cur["raw"], j = join(cur["raw"], ln)
                if j:
                    joins.append((page, cur["raw"][-40:]))
    for e in entries:
        e["raw_ocr"] = e["raw"]
        e["raw"] = fix_latin(e["raw"], e["page"])
        pm = re.match(r"\*\*.+?\*\*(?:\^\d)?\.?\s*\[([^\]]{1,6})\]", e["raw"])
        if pm:
            POS_LABELS.add(pm.group(1))
    # 词表：乾隆本全文 + 单个词的词头 + 单字母词。用来把被 GPT 拆成两半的词合回去。
    vocab = load_manroto_vocab() | {"a", "e", "i", "o"}
    heads1, heads_multi = set(), []
    for e in entries:
        m = re.match(r"\*\*(.+?)\*\*", e["raw"])
        if m:
            for x in (to_mollendorff(x.strip()) for x in m.group(1).split(",") if x.strip()):
                (heads_multi.append(x.split()) if " " in x else heads1.add(x))
    vocab |= heads1
    # 本来就分开写的不合：词头开头两个词，连起来又另是一个词头（ine mene / inemene、la li / lali、ele tele akū / eletele）。
    # 只认开头、又要另有连写词头：GPT 拆错的多在长词头中间（boigon i jur gan），或拆的是词头本身（okdom bi），
    # 这两种都没有另一个连写词头（Claude 定，2026-11-30 对全书核过）
    apart = {(t[0], t[1]) for t in heads_multi if t[0] + t[1] in heads1}
    merges = []
    word = re.compile(r"[a-z']+")

    def fix_splits(text, page):
        while True:
            ws = list(word.finditer(text))
            for x, y in zip(ws, ws[1:]):
                if text[x.end():y.start()] != " ":
                    continue
                a, b = x.group(), y.group()
                ma, mb, mab = to_mollendorff(a), to_mollendorff(b), to_mollendorff(a + b)
                if (ma, mb) in apart:
                    continue
                if (mab in vocab and (ma not in vocab or mb not in vocab)) or \
                        (b == "bi" and a.endswith("m") and ma not in vocab):
                    merges.append((page, f"{a} {b}"))
                    text = text[:x.end()] + text[y.start():]
                    break
            else:
                return text

    guess = re.compile(r"(?<=[a-z'])〔\?([a-z']{1,3})〕|〔\?([a-z']{1,3})〕(?=[a-z'])")
    n_guess = 0
    for e in entries:
        g = guess.findall(e["raw"])
        if g:  # 拉丁词里拿不准的字母：采用 GPT 猜的，记在 guessed 里
            e["guessed"] = ["".join(x) for x in g]
            n_guess += len(g)
        e["raw"] = fix_splits(guess.sub(lambda m: m.group(1) or m.group(2), e["raw"]), e["page"])
    heads = set()
    for i, e in enumerate(entries):
        head, hom, forms, pos, rest = parse_head(e["raw"])
        e.update(id=i, head_raw=head, head=to_mollendorff(head) if head else None, homonym=hom,
                 forms_raw=forms, forms=[to_mollendorff(x) for x in forms], pos=pos)
        if e["kind"] == "M":
            parent = i
        e["parent"] = None if e["kind"] == "M" else parent
        e["senses"] = split_senses(rest, MAIN_SENSE if e["kind"] == "M" else SUB_SENSE)
        for s in e["senses"]:
            s["examples"] = examples(s["text"])
        if head:
            heads.update(head.split())
    out_dir = src.parent
    with open(out_dir / "entries.jsonl", "w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")

    # 合不回去的：还剩下的单个字母（a e i o 以外），多半是拆开的词
    split_suspects = []
    for e in entries:
        for x in word.finditer(e["raw"]):
            if len(x.group()) == 1 and x.group() not in "aeiou":
                split_suspects.append((e["page"], e["head_raw"], e["raw"][max(0, x.start() - 12):x.end() + 12]))
    no_head = [e for e in entries if not e["head_raw"]]
    no_pos = [e for e in entries if e["kind"] == "M" and not e["pos"]]
    n_ex = sum(len(s["examples"]) for e in entries for s in e["senses"])
    rep = [f"# 词典转文字检查报告", "",
           f"* 页数 {len(files)}，词条 {len(entries)}（主 {sum(e['kind']=='M' for e in entries)}，副 {sum(e['kind']=='S' for e in entries)}），带出处例句 {n_ex}",
           f"* 拿不准的字 〔?〕 共 {sum(page_flags.values())} 处", f"* 行末连字符合并 {len(joins)} 处",
           f"* 自动合回去的拆开词 {len(merges)} 处；拉丁词里拿不准的字母采用 GPT 猜的 {n_guess} 处（原样都另存在 raw_ocr）",
           f"* 拉丁词里的怪字母换回普通字母 {sum(latin_fixes.values())} 处，其中认成别的文字、换成 〔?〕 的 {len(alien_hits)} 处", "",
           "## 自动合回去的", ""]
    rep += [f"* p{p}：`{s}`" for p, s in merges] or ["* 无"]
    rep += ["", "## 拉丁词里换掉的怪字母（附加符号、俄文形近字母）", ""]
    rep += [f"* `{x}`" + (f" ×{c}" if c > 1 else "") for x, c in latin_fixes.most_common()] or ["* 无"]
    rep += ["", "## 认成别的文字的（换成了 〔?〕，要对原图补）", ""]
    rep += [f"* p{p}：`{w}`" for p, w in alien_hits] or ["* 无"]
    rep += ["", f"## 按编号改回来的出处简称（{len(src_fixes)} 处）", ""]
    rep += [f"* {x}" for x, c in Counter(src_fixes).most_common()] or ["* 无"]
    rep += ["", "## 还剩下的单个字母（多半是拆开的词，没合回去）", ""]
    rep += [f"* p{p} {h}：`{s}`" for p, h, s in split_suspects] or ["* 无"]
    rep += ["", "## 找不到黑体词头的词条", ""] + ([f"* p{e['page']}：{e['raw'][:60]}" for e in no_head] or ["* 无"])
    rep += ["", "## 主词条没有词类", ""] + ([f"* p{e['page']} {e['head_raw']}" for e in no_pos] or ["* 无"])
    rep += ["", "## 每页拿不准的字数（多的在前）", ""]
    rep += [f"* p{p}：{c}" for p, c in page_flags.most_common() if c]
    rep += ["", "## GPT 自己报的拿不准的地方", ""]
    for p, nt in sorted(notes.items()):
        rep += [f"### p{p}", "", nt, ""]
    (out_dir / "check_report.md").write_text("\n".join(rep), encoding="utf-8")
    print(f"{len(files)} pages, {len(entries)} entries, {n_ex} examples, {len(merges)} merged, "
          f"{len(split_suspects)} single-letter left, {len(no_head)} no-head, {len(no_pos)} no-pos")


if __name__ == "__main__":
    main()
