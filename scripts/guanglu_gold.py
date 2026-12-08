"""广禄本定稿转写 → 训练标签：按 v2.1 4.3 换占位符、删补入字、按原档叶码切面、配 1969 版单页图。

用法：uv run python scripts/guanglu_gold.py <定稿目录> <notes.jsonl> <出目录>
出：<出目录>/pairs.csv（每面一行）、labels/<册>_<面>.txt、problems.csv（没能配对或要人看的）。
脚本只按规则搬动、删除、替换识别出的文字，不改写任何一个词（Anthropic 条款：标签不经 Claude 生成）。
"""
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
from guanglu_ocr import BODY, OFFSET  # noqa: E402

CE = {1: "荒字", 2: "昃字"}
# 面号 → 1969 页码：第 n 叶 a 面 = BASE + 2n - 1，b 面 = BASE + 2n；只写一面的叶（不带 a/b）算 a 面。
# 第 1 册 BASE=0 是拿空白页核过的；第 2 册由书影定位点定（见 fit_base）。Claude 定。
BASE = {1: 0, 2: None}
# 书影定位点：(册, 书页, 1969 页)。书影跨两个书页（图注写"请参阅第某、某页译文"），对应同时跨着这两页的那一面。
ANCHORS = [(2, 109, 415), (2, 150, 459), (2, 151, 460), (2, 213, 526), (2, 214, 527)]
# 档册末尾面号和页码错开的地方：(册, 从第几叶, 从哪一面起, 页码往后挪几页)，取最后一条够得着的。
# 2026-12-03 拿全书识别稿对出来的：荒字第 264 页是空白、132b 在第 265 页，133 起每叶只写一面、在第 267 页起的单数页；昃字末三面在书上的次序是 139b、138b、139a（第 570–572 页）。
SHIFTS = [(1, 132, "b", 1), (1, 133, "a", 2), (2, 138, "b", 1), (2, 139, "b", -2)]

FOLIO = re.compile(r"(?<![\w/])([A-Z]?\d+[ab]?)\s*/\s*([A-Z]?\d+[ab]?)(?![\w/])")
NOTE = re.compile(r"[(（]\s*[註注][一二三四五六七八九十、，,\s]*[)）]")
SIDE = re.compile(r"^([A-Z]?)(\d+)([ab]?)$")


LETTER_VOL = {"A": 1, "B": 2}  # 凡例简目：A 荒字、B 昃字，都在 1969 版第 1 册；别的字母不在这一册
# 验证集：按 1969 页码整段留，荒字、昃字各两段，都从 a 面起、b 面止（Claude 2026-11-30 定）。
# 段的位置取各档册配上的面排到三成和七成半处，每段约占该档册配上面数的 8.75%，合计约 18%。
# 按页码定死，以后待查的面放行了也落在原来那边，不会让训练和验证串段。
VAL_PAGES = [(73, 88), (193, 224), (371, 394), (493, 520)]


def split_of(page):
    if not page:
        return ""
    return "val" if any(a <= page <= b for a, b in VAL_PAGES) else "train"


def side_page(vol, sid, bases, blank=None):
    """只写一面的叶（不带 a/b）：两页里只有一页有字就配那页，否则算 a 面。"""
    m = SIDE.match(sid or "")
    if not m:
        return None
    v = LETTER_VOL.get(m.group(1)) if m.group(1) else vol
    base = bases.get(v)
    if base is None:
        return None
    n = int(m.group(2))
    a = base + 2 * n - 1
    for sv, leaf, side, by in SHIFTS:
        if v == sv and (n, m.group(3) or "a") >= (leaf, side):
            a = base + 2 * n - 1 + by
    if m.group(3) == "b":
        return a + 1
    if not m.group(3) and blank is not None and blank.get(a) and blank.get(a + 1) is False:
        return a + 1
    return a


def load_pages(d, vol):
    a, b = BODY[vol]
    pages = []
    for p in range(a, b + 1):
        f = Path(d) / f"{vol}_{p:03d}.txt"
        if f.exists():
            t = unicodedata.normalize("NFC", f.read_text(encoding="utf-8"))
            t = NOTE.sub(lambda m: f" {m.group(0)} ", t)  # 注号和前后的词隔开，免得把叶码粘住
            t = re.sub(r"([A-Z]?\d+[ab]?\s*/\s*[A-Z]?\d+[ab]?)", lambda m: f" {m.group(1)} ", t)  # 叶码排得紧会粘词；转写里不出现数字
            t = re.sub(r"(?<=[^\s(（【])([(（【])", lambda m: " " + m.group(1), t)  # 括号粘在前一个词上
            t = re.sub(r"([)）】])(?=[^\s)）】,.])", lambda m: m.group(1) + " ", t)  # 括号后面粘着词
            pages.append((p - OFFSET[vol], [l.split() for l in t.splitlines() if l.strip()]))
    return pages


def tokens(pages):
    """[(词, 书页, 行号)]，行号从 1 起，按书页内的拉丁行数。"""
    return [(w, bp, ln) for bp, lines in pages for ln, ws in enumerate(lines, 1) for w in ws]


MAX_SPAN = 300


def is_folio(w):
    return bool(FOLIO.fullmatch(NOTE.sub("", w).rstrip(",.")))


def norm_w(w):
    return re.sub(r"[*,.()（）【】]", "", w).lower()


def near(a, b, phrase=False):
    """词相同，或长词差一两个字母（注文和正文写法常差一点）；几个词连着比时，三四个字母的词也许差一个。"""
    if a == b:
        return True
    if min(len(a), len(b)) < (3 if phrase else 5) or abs(len(a) - len(b)) > 2:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] <= max(1, max(len(a), len(b)) // 4)


def find_marker(tok, page, label, used):
    """注所在书页上对应的 (註X) 记号位置。"""
    num = re.sub(r"[註注\s]", "", label or "")
    for i, (w, bp, _) in enumerate(tok):
        if bp == page and NOTE.fullmatch(w) and i not in used and (not num or num in w):
            return i
    return None


LATIN_RUN = re.compile(r"[a-zūšžéō']+(?:\s+[a-zūšžéō']+)*")


def find_span(tok, n, used):
    """按附录二的起止（书页、行、起首词、结尾词）找位置，返回 (i, j) 半开区间或 None。
    起首词没给：有行号就从那行开头算；注文写"此處(的) xxx 二字"就取注文里的拉丁词。
    没写结尾词的到注号为止。只在注所在页前后一页里找；超过 MAX_SPAN 个词当没找到。比词时跳过注号。"""
    page = n.get("page")
    st, en = dict(n.get("start") or {}), dict(n.get("end") or {})
    m = find_marker(tok, page, n.get("note"), used)
    if m is not None:
        used.add(m)
    pages = {page, (page or 0) - 1, (page or 0) + 1, st.get("page"), en.get("page")} - {None}
    idx = [i for i, t in enumerate(tok) if t[1] in pages and not NOTE.fullmatch(t[0])
           and not re.fullmatch(r"[(（].*[)）][,.]?", t[0])]  # 比词时跳过注号和单个括号词（删去的字）
    if not idx:
        return None
    if not st.get("words"):
        run = LATIN_RUN.search(n.get("text", ""))
        if st.get("line") and st.get("page"):
            first = [i for i in idx if tok[i][1] == st["page"] and tok[i][2] == st["line"]]
            if not first:
                return None
            i = first[0]
        elif run and re.search(r"此處.{0,6}?[的之]?\s*$", n["text"][:run.start()]):
            st["words"] = run.group(0)
            i = None
        else:
            return None
    else:
        i = None

    def locate(pt, k0, last):
        ws = [norm_w(w) for w in re.sub(r"[(（][^)）]*[)）]", " ", pt["words"]).split()]  # 括号里删去的字不比
        if not ws:
            return None
        best = None
        for k in range(k0, len(idx) - len(ws) + 1):
            if all(near(norm_w(tok[x][0]), w, len(ws) > 1) for x, w in zip(idx[k:k + len(ws)], ws)):
                bp, ln = tok[idx[k]][1], tok[idx[k]][2]
                s = (0 if pt.get("page") in (None, bp) else 5) + (0 if pt.get("line") is None else abs(pt["line"] - ln))
                if m is not None and pt.get("line") is None:
                    gap = m - idx[k]
                    s += gap / 100 if gap >= 0 else 2 - gap / 100  # 没给行号时，取注号前面离它最近的一处
                if best is None or s < best[0]:
                    best = (s, k + len(ws) - 1 if last else k)
        return None if best is None or best[0] > 4.5 else best[1]

    if i is None:
        k = locate(st, 0, False)
        if k is None:
            return None
        i = idx[k]
    k_i = idx.index(i)
    if en.get("words"):
        k = locate(en, k_i, True)
        j = None if k is None else idx[k] + 1
    elif not re.search(r"[起至]", n.get("text", "")) and st.get("words"):
        j = idx[min(k_i + len(re.sub(r"[(（][^)）]*[)）]", " ", st["words"]).split()), len(idx)) - 1] + 1
    elif en.get("line") and (en.get("page") or page):
        last = [x for x in idx if tok[x][1] == (en.get("page") or page) and tok[x][2] == en["line"]]
        j = last[-1] + 1 if last else None
    elif m is not None and i < m <= i + MAX_SPAN:
        j = m
    elif st.get("words"):
        j = idx[min(k_i + len(st["words"].split()), len(idx)) - 1] + 1
    else:
        j = None
    if j is None or j - i > MAX_SPAN:
        return None
    return i, j


def apply_notes(tok, notes, vol, probs):
    """附录二：增添的字包成 [INSERT: …]；据他本补入的字（原档残破处）换成 [UNCLEAR]（Claude 定）；
    移排的记下书页，所在的面标待查。叶码、注号永远原样留着。返回 (新词流, 待查书页集合)。"""
    act, sus, used = {}, {}, set()
    for k, n in enumerate(x for x in notes if x.get("vol") == vol):
        typ = n.get("type")
        if typ == "moved":
            for p in ((n.get("start") or {}).get("page"), (n.get("end") or {}).get("page"), n.get("page")):
                if p:
                    sus[p] = "附录二说有移排，待查"
            continue
        if typ not in ("supplement", "added"):
            continue
        span = find_span(tok, n, used)
        if span is None:
            whole_leaf = typ == "supplement" and not (n.get("start") or {}).get("words")
            if not whole_leaf:
                probs.append({"what": f"附录二注找不到起止（{'增添' if typ == 'added' else '补入'}），这条没处理",
                              "where": f"第{vol}册书第{n.get('page')}页{n.get('note')}", "detail": n.get("text", "")[:80]})
                if typ == "supplement" and n.get("page"):
                    sus.setdefault(n["page"], "附录二的补入没处理，待查")
            continue
        for i in range(*span):
            if not is_folio(tok[i][0]) and not NOTE.fullmatch(tok[i][0]):
                act[i] = ("unc" if typ == "supplement" else "ins", k)
    out, i = [], 0
    while i < len(tok):
        a = act.get(i)
        if a is None:
            out.append(tok[i])
            i += 1
            continue
        j = i
        while j < len(tok) and act.get(j) == a:
            j += 1
        seg = tok[i:j]
        opens, body, closes = pull_brackets(" ".join(x[0] for x in seg))
        # 注的起止切在括号中间时，没配对的括号挪到占位符外面，让涂掉的字把整段增添/补入包进去（Claude 定）
        mid = ("[UNCLEAR]" if a[0] == "unc" else "[INSERT: " + body + "]", seg[0][1], seg[0][2])
        out += [(c, seg[0][1], seg[0][2]) for c in closes] if opens and closes else []
        out += [(o, seg[0][1], seg[0][2]) for o in opens] + [mid]
        out += [] if opens and closes else [(c, seg[-1][1], seg[-1][2]) for c in closes]
        i = j
    return out, sus


def split_sides(tok, vol, probs, line_sides=None):
    """按叶码切成面：[(面号, [词…], {书页})]。给了 line_sides 就顺手记下 (书页, 行) → {有字落在这行的面号}。"""
    sides = []
    cur, words, bps, lns = None, [], set(), set()

    def close():
        sides.append((cur, words, bps))
        if line_sides is not None and words:
            for k in lns:
                line_sides.setdefault(k, set()).add(cur)

    for w, bp, ln in tok:
        m = FOLIO.fullmatch(NOTE.sub("", w).rstrip(",."))
        if m:
            left, right = m.group(1), m.group(2)
            if cur is None:
                cur = left
            elif left != cur:
                probs.append({"what": "叶码接不上", "where": f"第{vol}册书第{bp}页第{ln}行",
                              "detail": f"上一面是 {cur}，这里写 {left}/{right}，两面的字混在一段里"})
                cur = f"{cur}+{left}"
            close()
            cur, words, bps, lns = right, [], {bp}, set()
            continue
        words.append(w)
        bps.add(bp)
        lns.add((bp, ln))
    close()
    return [s for s in sides if s[1]]


CONFLICT = "两位裁判意见不一致，待查"


def final_lines(c, linemap):
    """冲突在正本里的行号换成定稿里的行号（写回时记的 _linemap.json）。这行在定稿里整行没了就取前后两行。"""
    lines = range(c["line"], c["line"] + c.get("main_nl", 0) + 1)
    m = linemap.get(c["page"])
    if m is None:
        return set(lines)
    m = {int(k): v for k, v in m.items()}
    out = set()
    for ln in lines:
        if ln in m:
            out.add(m[ln])
        else:
            out |= {m[k] for k in (max((k for k in m if k < ln), default=None), min((k for k in m if k > ln), default=None))
                    if k is not None}
    return out


def conflict_sides(conflicts, vol, line_sides, linemap=None):
    """冲突所在的面。返回 ({面号: [冲突…]}, [找不到面的冲突])。冲突跨几行（main_nl）就把这几行上的面都算上。"""
    out, lost = {}, []
    for c in conflicts:
        if c["vol"] != vol:
            continue
        hit = set()
        for ln in final_lines(c, linemap or {}):
            hit |= line_sides.get((c["book_page"], ln), set())
        for sid in hit:
            out.setdefault(sid, []).append(c)
        if not hit:
            lost.append(c)
    return out, lost


OPEN, CLOSE = "(（【", ")）】"
PAIR = {")": "(", "）": "(", "（": "(", "】": "【"}


def pull_brackets(s):
    """拣出 s 里没配对的括号。返回 (没配上的开括号, 去掉它们后的 s, 没配上的闭括号)。"""
    stack, drop, closes = [], set(), []
    for i, c in enumerate(s):
        if c in OPEN:
            stack.append(i)
        elif c in CLOSE:
            if stack and PAIR.get(s[stack[-1]], s[stack[-1]]) == PAIR[c]:
                stack.pop()
            else:
                drop.add(i)
                closes.append(c)
    drop |= set(stack)
    return [s[i] for i in stack], "".join(c for i, c in enumerate(s) if i not in drop).strip(), closes


def cut_brackets(words):
    """(开头多出来几个闭括号, 结尾没闭上几个开括号)，看涂掉的字是不是跨了面。"""
    opens, _, closes = pull_brackets(NOTE.sub(" ", " ".join(words)))
    return len(closes), len(opens)


LAB_TOK = re.compile(r"\[INSERT: |\[UNCLEAR\]|[(（【)）】\]]|[^(（【)）】\[\]]+|\[")


def to_label(words):
    """符号换占位符。返回 (标签, 带*的词列表, 注号列表)。
    括号可以套着别的记号（涂掉的字里有改第二遍的、有后加的），换出来也套着；
    一面开头多出来的闭括号、结尾没闭上的开括号，是涂掉的字跨了面，各自补齐（Claude 定）。"""
    text = " ".join(words)
    notes = NOTE.findall(text)
    text = NOTE.sub(" ", text)
    stars = [w.strip("()【】,.") for w in text.split() if "*" in w]
    text = text.replace("*", "")
    text = re.sub(r"[(（]\s*[一-鿿]+\s*[)）]", " … ", text)  # 括号汉字记号（止、訂等）→ [UNCLEAR]（制作人 2026-11-30 定），先变成省略号由下面统一换
    root = ["root", []]
    stack = [root]
    for t in LAB_TOK.findall(text):
        kind = {"(": "del", "（": "del", "【": "del2", "[INSERT: ": "ins"}.get(t)
        if kind:
            node = [kind, []]
            stack[-1][1].append(node)
            stack.append(node)
            continue
        want = {")": "del", "）": "del", "】": "del2", "]": "ins"}.get(t)
        if want is None:
            stack[-1][1].append(t)
        elif any(n[0] == want for n in stack[1:]):
            while stack.pop()[0] != want:  # 中间没闭上的一并闭上
                pass
        elif len(stack) == 1 and want != "ins":  # 一面开头的闭括号：前面的字都是从上一面涂过来的
            root[1] = [[want, root[1]]]
        else:
            stack[-1][1].append(t)  # 对不上的原样留着，后面会标待查

    def render(n):
        if isinstance(n, str):
            return re.sub(r"…+|\.{3,}", " [UNCLEAR] ", n)
        body = re.sub(r"\s+", " ", " ".join(render(x) for x in n[1])).strip()
        if n[0] == "root":
            return body
        if n[0] == "del" and (body == "[UNCLEAR]" or not body):
            return "[DEL]"
        return f"[{ {'del': 'DEL', 'del2': 'DEL2', 'ins': 'INSERT'}[n[0]] }: {body}]"

    return render(root), stars, notes


def fit_base(sides_by_bp):
    """第 2 册：书影跨两个书页，取同时跨着这两页的那一面；试每个 BASE，看几个定位点落到对应的 1969 页上，取最多的。"""
    best = None
    for base in range(250, 350):
        ok = 0
        for vol, bp, page in ANCHORS:
            span = sides_by_bp.get(bp, set()) & sides_by_bp.get(bp + 1, set())
            if len(span) == 1 and side_page(vol, next(iter(span)), {vol: base}) == page:
                ok += 1
        if best is None or ok > best[0]:
            best = (ok, base)
    return best


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    final_dir, notes_file, out_dir = sys.argv[1:4]
    conflicts = [json.loads(l) for l in open(sys.argv[4], encoding="utf-8")] if len(sys.argv) > 4 else []
    lm = Path(final_dir) / "_linemap.json"
    linemap = json.loads(lm.read_text(encoding="utf-8")) if lm.exists() else {}
    out = Path(out_dir)
    (out / "labels").mkdir(parents=True, exist_ok=True)
    for f in (out / "labels").glob("*.txt"):
        f.unlink()
    notes = [json.loads(l) for l in open(notes_file, encoding="utf-8")] if Path(notes_file).exists() else []
    # 附录二续条：note 为空、自己没有起首词的，并回上一条（补结尾、补类型）；页码为空的接上一条的页码
    merged = []
    for n in notes:
        prev = merged[-1] if merged and merged[-1]["vol"] == n["vol"] else None
        if prev and not n.get("note") and not (n.get("start") or {}).get("words"):
            prev["text"] = prev.get("text", "") + n.get("text", "")
            if (n.get("end") or {}).get("words") or (n.get("end") or {}).get("line"):
                prev["end"] = n["end"]
            if prev.get("type") == "other" and n.get("type") != "other":
                prev["type"] = n["type"]
            continue
        if n.get("page") is None and prev:
            n["page"] = prev["page"]
        merged.append(n)
    notes = merged
    manifest = {int(r["page_1969"]): r for r in csv.DictReader(open(ROOT / "01_data_prep/manifest.csv", encoding="utf-8-sig"))}
    blank = {p: r["blank"] != "0" for p, r in manifest.items()}
    probs, rows = [], []
    bases, cut = dict(BASE), {}
    for vol in (1, 2):
        pages = load_pages(final_dir, vol)
        if not pages:
            continue
        tok, sus = apply_notes(tokens(pages), notes, vol, probs)
        line_sides = {}
        cut[vol] = (split_sides(tok, vol, probs, line_sides), sus, line_sides)
        if bases[vol] is None:
            by_bp = {}
            for sid, _, bps in cut[vol][0]:
                for bp in bps:
                    by_bp.setdefault(bp, set()).add(sid)
            ok, bases[vol] = fit_base(by_bp)
            print(f"第{vol}册 BASE={bases[vol]}，书影定位点对上 {ok}/{sum(1 for a in ANCHORS if a[0] == vol)}")
    n_conf = 0
    for vol, (sides, sus, line_sides) in cut.items():
        cmap, lost = conflict_sides(conflicts, vol, line_sides, linemap)
        for c in lost:
            probs.append({"what": "两位裁判意见不一致，但找不到在哪一面", "where": f"第{vol}册书第{c['book_page']}页第{c['line']}行",
                          "detail": f"原文 {c['main']!r} ｜ GPT 裁 {c['gpt']!r} ｜ 第二裁判 {c['second']!r}"})
        seen = {}
        cuts = [cut_brackets(w) for _, w, _ in sides]
        for k, (sid, words, bps) in enumerate(sides):
            raw_brackets = any(("[" in w or "]" in w) and not w.startswith("[INSERT") and w != "[UNCLEAR]" for w in words)
            label, stars, nts = to_label(words)
            page = side_page(vol, sid, bases, blank)
            flag = []
            if (cuts[k][0] and (k == 0 or not cuts[k - 1][1])) or (cuts[k][1] and (k + 1 == len(sides) or not cuts[k + 1][0])):
                flag.append("涂掉的字跨面，但前后那一面的括号接不上，待查")
            if re.search(r"[()（）【】]", label):
                flag.append("标签里还有没换掉的括号（涂掉的字跨到下一面，或套着别的记号），待查")
            if raw_brackets:
                flag.append("转写里有方括号，和占位符写法撞了，待查")
            if sid is None:
                flag.append("开头没有叶码")
            elif SIDE.match(sid) and SIDE.match(sid).group(1) not in ("", *LETTER_VOL):
                flag.append("别册插页（不在 1969 版第 1 册），不配对")
            elif "+" in sid:
                flag.append("叶码接不上，不配对")
            if page is None and not flag:
                flag.append("算不出 1969 页码")
            if page is not None:
                r = manifest.get(page)
                if r is None or not r["file"] or not (ROOT / "01_data_prep" / r["file"]).exists():
                    flag.append("1969 版缺这一页")
                elif r["blank"] != "0":
                    flag.append("落在空白页上")
                elif r["ce"] != CE[LETTER_VOL.get(SIDE.match(sid).group(1), vol)]:
                    flag.append("落到别的档册里")
            flag += sorted({sus[bp] for bp in bps if bp in sus})
            if sid in seen:
                flag.append("同一面出现两次")
            seen[sid] = 1
            if sid in cmap:
                if not flag:
                    n_conf += 1  # 只因为这个才不进训练的面
                flag.append(CONFLICT)
            key = f"{vol}_{sid}"
            (out / "labels" / f"{key.replace('+', '_')}.txt").write_text(label + "\n", encoding="utf-8")
            r = manifest.get(page) if page else None
            if r is not None and not r["file"]:
                r = None
            rows.append({"vol": vol, "ce": CE[vol], "side": sid, "page_1969": page or "", "split": split_of(page),
                         "image": r["file"] if r else "", "book_pages": ",".join(map(str, sorted(bps))),
                         "ok": "" if flag else "1", "flags": "；".join(flag), "chars": len(label),
                         "ink": r["ink"] if r else "", "star_words": " ".join(stars), "note_marks": " ".join(nts),
                         "label": label})
            for fl in flag:
                where = f"第{vol}册 面 {sid}（书第 {','.join(map(str, sorted(bps)))} 页）"
                if fl == CONFLICT:  # 每处冲突一行，写明两位怎么裁的
                    for c in cmap[sid]:
                        probs.append({"what": fl, "where": f"{where} 第{c['book_page']}页第{c['line']}行",
                                      "detail": f"原文 {c['main']!r} ｜ 对照 {c['ref']!r} ｜ GPT 裁 {c['gpt']!r} ｜ "
                                                f"第二裁判 {c['second']!r}"})
                    continue
                probs.append({"what": fl, "where": where, "detail": label[:60]})
    # 同一张照片被两面配上（别册插入的 B/A 叶和本册录的同一叶）：留本册那份，另一份标出来不进训练
    by_page = {}
    for r in rows:
        if r["ok"]:
            by_page.setdefault(r["page_1969"], []).append(r)
    for page, rs in by_page.items():
        if len(rs) < 2:
            continue
        native = [r for r in rs if SIDE.match(r["side"]).group(1) == ""] or rs[:1]
        for r in rs:
            if r is not native[0]:
                r["ok"], r["flags"] = "", "同一张照片已由本册的那一面配上，这份不用"
                probs.append({"what": r["flags"], "where": f"第{r['vol']}册 面 {r['side']}（1969 第 {page} 页）",
                              "detail": r["label"][:60]})
    with open(out / "pairs.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(out / "problems.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, ["what", "where", "detail"])
        w.writeheader()
        w.writerows(probs)
    ok = sum(1 for r in rows if r["ok"])
    print(f"共 {len(rows)} 面，配上 {ok} 面，要看的 {len(probs)} 条 → {out}")
    if conflicts:
        print(f"两位裁判意见不一致 {len(conflicts)} 处，落在 {sum(1 for r in rows if CONFLICT in r['flags'])} 面；"
              f"其中只因为这个才不进训练的 {n_conf} 面")


if __name__ == "__main__":
    main()
