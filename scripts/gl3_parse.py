"""把 GPT 认的广禄本三层拆开（translation_flow.md 第 13 节）。

用法：python scripts/gl3_parse.py            拆全部，出 pages.jsonl 和 check_report.md
      python scripts/gl3_parse.py --review [v1_p040 ...]   出对照页 review.html（不给就随机 8 页）
输出在 05_translation/guanglu3/，书在版权期，不进 git。
"""
import html
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
G3 = ROOT / "05_translation" / "guanglu3"
OCR = G3 / "ocr"
OFFSET = {1: 23, 2: 12}  # 书页 = PDF 页 - OFFSET（第 1 册 PDF 40 页 = 书 17 页，第 2 册 PDF 60 页 = 书 48 页）
# 词{汉字} 后面紧跟的标点、括号、(註一) 这类都算词尾记号，到下一个字母或数字为止
TOK = re.compile(r"([^\s{}]+)\{([^{}]*)\}([^\s{}a-zA-Z0-9ūšž]*)|(\S+)")
LAT = re.compile(r"[a-zūšž]")
LEAF = re.compile(r"\d.*/|/.*\d|^\d+[ab]$")  # 20b/21a、B14a/B14b、R85/R83，GPT 偶尔把叶码拆成 70b 和 /71a
LEAF_SEG = re.compile(r"^([A-Z]?)([0-9lIoO]+)([ab]?)$")
DIGIT_FIX = str.maketrans("lIoO", "1100")


def fix_leaf(s):
    """叶码里认成字母的数字改回来：R1oob → R100b（GPT 把 1、0 认成 l、o，2026-12-01 加）。"""
    out = []
    for seg in s.split("/"):
        m = LEAF_SEG.match(seg)
        out.append(m[1] + m[2].translate(DIGIT_FIX) + m[3] if m else seg)
    return "/".join(out)


def leaf_items(w, fixes):
    """叶码，后面可能贴着 (註二) 这类记号：拆开，叶码里的错字改掉。"""
    cut = re.search(r"[(（]", w)
    leaf, mark = (w[:cut.start()], w[cut.start():]) if cut and cut.start() > 0 else (w, "")
    fixed = fix_leaf(leaf)
    if fixed != leaf:
        fixes.append(f"叶码 {leaf} → {fixed}")
    return [{"leaf": fixed}] + ([{"mark": mark}] if mark else [])


def sections(text):
    out, cur = {}, None
    for ln in text.splitlines():
        m = re.match(r"^###\s*(\S+)", ln)
        if m:
            cur = m.group(1)
            out[cur] = []
        elif cur:
            out[cur].append(ln.rstrip())
    return out


GLUED = re.compile(r"^(.*?)([(【]?[a-zA-Zūšž][a-zA-Zūšž'*]*[)】]?\*?)((?:[(（]註[^)）]*[)）])*)$")


def split_glued(w, z, p, fixes):
    """词前后紧贴着的叶码、记号拆开（R100b/R100a(註三)hanggūbai{杭古拜}、siren(註){線}）；词里认成大写的字母改小写。"""
    g = GLUED.match(w)
    if not g or (not g.group(1) and not g.group(3) and g.group(2).islower()):
        return [{"m": w, "z": z, "p": p}]
    lead, core, tail = g.groups()
    out = []
    if lead:
        out += leaf_items(lead, fixes) if LEAF.search(lead) else [{"mark": lead}]
    if core != core.lower():
        core = core.lower()
    out.append({"m": core, "z": z, "p": tail + p})
    fixes.append(f"{w} → " + " ".join(x.get("leaf") or x.get("mark") or x["m"] for x in out) + (f" {tail}" if tail else ""))
    return out


def parse_line(ln, fixes):
    items = []
    toks = list(TOK.finditer(ln))
    k = 0
    while k < len(toks):
        m = toks[k]
        if m.group(1) is not None:
            items += split_glued(m.group(1), m.group(2).strip(), m.group(3), fixes)
            k += 1
            continue
        w = m.group(4)
        if LEAF.search(w):
            items += leaf_items(w, fixes)
        elif not LAT.search(w):
            items.append({"mark": w})
        else:
            # 没带花括号的几段 + 带花括号的最后一段：GPT 把一个词拆开了（hend uhe{說了}、muj an ggao{果真嗎}）
            lead = re.match(r"[^a-zūšž(*']*", w).group(0)  # ○(suw 前面的 ○ 是记号
            if lead:
                items.append({"mark": lead})
                w = w[len(lead):]
            parts, j = [w], k + 1
            while j < len(toks) and toks[j].group(4) is not None and re.fullmatch(r"[a-zūšž'*]+", toks[j].group(4)):
                parts.append(toks[j].group(4))
                j += 1
            if j < len(toks) and toks[j].group(1) is not None:
                nxt = toks[j]
                parts.append(nxt.group(1))
                fixes.append(f"{' '.join(parts)} → {''.join(parts)}")
                items.append({"m": "".join(parts), "z": nxt.group(2).strip(), "p": nxt.group(3)})
                k = j + 1
                continue
            items += [{"m": x, "z": "", "p": "", "nobrace": True} for x in parts]
            k = j
            continue
        k += 1
    return items


def parse_page(path):
    v, n = map(int, re.match(r"v(\d)_p(\d+)", path.stem).groups())
    sec = sections(path.read_text(encoding="utf-8"))
    fixes = []
    lines = [parse_line(ln, fixes) for ln in sec.get("对照", []) if ln.strip()]
    zh = "".join(ln.strip() for ln in sec.get("汉译", []) if ln.strip())
    notes = "\n".join(ln for ln in sec.get("说明", []) if ln.strip())
    return {"key": path.stem, "vol": v, "pdf_page": n, "book_page": n - OFFSET[v], "lines": lines,
            "zh": "" if zh == "无" else zh, "notes": "" if notes.strip("。 ") == "无" else notes, "fixes": fixes}


def main():
    pages = [parse_page(p) for p in sorted(OCR.glob("v*_p*.md")) if p.stat().st_size]
    with open(G3 / "pages.jsonl", "w", encoding="utf-8") as f:
        for p in pages:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    words = [w for p in pages for ln in p["lines"] for w in ln if "m" in w]
    rep = ["# 广禄本三层检查报告", "",
           f"* 页数 {len(pages)}（第 1 册 {sum(p['vol'] == 1 for p in pages)}，第 2 册 {sum(p['vol'] == 2 for p in pages)}），"
           f"满文词 {len(words)}，带汉字的 {sum(bool(w['z']) for w in words)}，叶码 {sum('leaf' in w for p in pages for ln in p['lines'] for w in ln)}",
           f"* 拿不准的字 〔?〕 共 {sum(json.dumps(p, ensure_ascii=False).count('〔?') for p in pages)} 处",
           f"* 自动改过的 {sum(len(p['fixes']) for p in pages)} 处（合回拆开的词、拆开贴着的记号、改叶码里的错字）", "", "## 自动改过的", ""]
    rep += [f"* {p['key']}：`{x}`" for p in pages for x in p["fixes"]] or ["* 无"]
    rep += ["", "## 没带花括号的词（多半是认字时漏了）", ""]
    rep += [f"* {p['key']}：`{w['m']}`" for p in pages for ln in p["lines"] for w in ln if w.get("nobrace")] or ["* 无"]
    rep += ["", "## 没有汉译的页", ""] + ([f"* {p['key']}" for p in pages if not p["zh"]] or ["* 无"])
    rep += ["", "## GPT 自己报的拿不准的地方", ""]
    for p in pages:
        if p["notes"]:
            rep += [f"### {p['key']}（书第 {p['book_page']} 页）", "", p["notes"], ""]
    (G3 / "check_report.md").write_text("\n".join(rep), encoding="utf-8")
    print(f"{len(pages)} pages, {len(words)} words, {sum(len(p['fixes']) for p in pages)} merged")


def review(keys):
    pages = {json.loads(ln)["key"]: json.loads(ln) for ln in (G3 / "pages.jsonl").read_text(encoding="utf-8").splitlines()}
    keys = keys or sorted(random.sample(sorted(pages), min(8, len(pages))))
    parts = ["<!doctype html><meta charset='utf-8'><title>广禄本三层对照</title><style>"
             "body{font-family:sans-serif;margin:16px;background:#f6f6f4}"
             "section{display:flex;gap:16px;margin-bottom:40px;background:#fff;padding:12px}"
             ".img{flex:1}.img img{width:100%;border:1px solid #ccc}.txt{flex:1;font-size:15px;line-height:1.5}"
             ".ln{margin:0 0 10px}.w{display:inline-block;text-align:center;margin:0 6px 2px 0;vertical-align:top}"
             ".w b{display:block;font-weight:normal}.w i{display:block;font-style:normal;color:#555}"
             ".leaf{color:#b00}.zh{border-top:1px solid #999;padding-top:8px}mark{background:#ffe08a}</style>",
             "<h1>广禄本三层对照</h1><p>左边是书的扫描图，右边是 GPT 认出来的：每个满文词下面是它的逐词汉字，"
             "红字是叶码，横线下是汉译。黄底是它标了拿不准的地方。挑几组，对着左边看字对不对、汉字是不是对在那个满文词下面。</p>"]
    for k in keys:
        p = pages[k]
        imgs = "".join(f"<img src='ocr/img/{im.name}'>" for im in sorted((OCR / "img").glob(f"{k}_*.png")))
        lines = []
        for ln in p["lines"]:
            ws = []
            for w in ln:
                if "m" in w:
                    ws.append(f"<span class='w'><b>{html.escape(w['m'] + w['p'])}</b><i>{html.escape(w['z']) or '&nbsp;'}</i></span>")
                else:
                    ws.append(f"<span class='w leaf'><b>{html.escape(w.get('leaf') or w.get('mark'))}</b><i>&nbsp;</i></span>")
            lines.append("<div class='ln'>" + "".join(ws) + "</div>")
        body = re.sub(r"〔\?[^〕]*〕", lambda m: f"<mark>{m.group(0)}</mark>", "".join(lines) + f"<div class='zh'>{html.escape(p['zh'])}</div>")
        parts.append(f"<section><div class='img'><h2>第 {p['vol']} 册 书第 {p['book_page']} 页（PDF {p['pdf_page']}）</h2>{imgs}</div>"
                     f"<div class='txt'>{body}</div></section>")
    (G3 / "review.html").write_text("\n".join(parts), encoding="utf-8")
    print(G3 / "review.html", keys)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--review":
        review(sys.argv[2:])
    else:
        main()
