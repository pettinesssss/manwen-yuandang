"""广禄本每一面 → 乾隆本（MANROTO）里文字最像的一段，逐词加权比对，出异文清单和每面 A/B/C 分级。

用法：uv run python scripts/ql_align.py [出目录]
  默认出到 04_diff_and_qa/diff_reports/guanglu_vs_qianlong/：
  异文清单.html（双击打开）、异文清单.csv、每面分级.csv、摘要.txt

做法（v2.1 第 4 步；没写到的细节是 Claude 定的）：
* 面和词的来历沿用 guanglu_gold.py：同一份定稿、同一套附录二处理和叶码切面，每个词带着书页和行号。
* 比的是原档改完以后的样子：涂掉的字（( )、【 】）拿出去，另看乾隆本收没收；后加的字（[INSERT]）去掉方括号照留；
  残缺（……、[UNCLEAR]、括号汉字记号）拿掉，乾隆本在那个位置多出来的字记作"广禄本残缺处"，不计分。
* 对齐不按日期：先用 ql_index 的指纹投票找最多 3 处候选，每处前后各放宽 WIDEN 词做逐词动态规划，取相似度最高的。
* 权重：写法差别（t/d、k/g/h、o/u/ū、a/e、s/š、b/p，第 3 天加了 b/f 和 SPELL 里几种写法，换完一样）0.15；连写分写（两个词连起来和另一边一个词一样，
  或只差写法差别）也算写法差别 0.15；别的替换、整词增删每个词 1.0。乾隆本标了缺文（---）的地方广禄本多出来的字不计分。
* 相似度 = 1 − 加权差别 ÷ 参与比对的广禄本词数（低于 0 记 0）。A ≥ 90%；B < 90%；
  C = 乾隆本里找不到：没有候选；相似度 < C_SIM 而且指纹票数不突出（见 located）；或参与比对的词不到 MIN_WORDS 个。
  位置找得准但相似度 < C_SIM 的算 B，说明里写"改动很大"。
"""
import csv
import difflib
import json
import re
import sys
import unicodedata
from functools import lru_cache
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
import guanglu_gold as gg  # noqa: E402
from ql_index import GAP, Qianlong, fmt_loc  # noqa: E402

G_DIR = ROOT / "01_data_prep" / "guanglu_ocr"
PAIRS = ROOT / "01_data_prep" / "gold" / "pairs.csv"
OUT = ROOT / "04_diff_and_qa" / "diff_reports" / "guanglu_vs_qianlong"

W_MINOR, W_FULL = 0.15, 1.0
# 动态规划里残缺处吞乾隆本的字、缺文处吞广禄本的字也要收一点代价，免得整面一股脑儿塞进缺文里白算满分；
# 这两种代价只管对齐，算相似度时不计（Claude 定）
DP_UNC, DP_GAP = 0.3, 0.9
OP_W = {"minor": W_MINOR, "spell": W_MINOR, "merge": W_MINOR, "split": W_MINOR, "sub": W_FULL, "g_only": W_FULL, "q_only": W_FULL}
A_SIM, C_SIM, MIN_WORDS, WIDEN = 0.90, 0.50, 8, 40
VOTE_MIN, VOTE_RATIO, NEAR = 30, 3, 400
# b/f：老满文 -bi、新满文 -fi，第 3 天按比对结果加进写法差别（制作人 2026-11-30 定）
MINOR = str.maketrans({"d": "t", "g": "k", "h": "k", "o": "u", "ū": "u", "e": "a", "š": "s", "p": "b", "f": "b"})
UNC = "[UNCLEAR]"
LONG_LINE, LONG_LINE_PAGES = 160, set()  # 书上一行拉丁字不到一百字符（Claude 定）


# ---------- 广禄本一面 → 词流 ----------

def load_notes(path):
    """附录二的注，续条并回上一条（和 guanglu_gold.main 里同一套规则）。"""
    if not Path(path).exists():
        return []
    merged = []
    for n in (json.loads(l) for l in open(path, encoding="utf-8")):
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
    return merged


def clean_word(w):
    w = unicodedata.normalize("NFC", w).replace("​", "")
    return re.sub(r"[,.;:?○*\[\]]", "", w).lower()


def face_tokens(words):
    """一面的原始词 [(词, 书页, 行)] → [{w, bp, ln, kind, ins, star, grp}]。
    kind：word 照常比；unc 残缺；del 涂掉的字（grp 是第几段涂改）。"""
    out, depth, grp = [], 0, 0

    def push(text, bp, ln, ins):
        nonlocal depth, grp
        text = gg.NOTE.sub(" ", text)
        text = re.sub(r"[(（]\s*[一-鿿]+\s*[)）]", " … ", text)
        for piece in re.findall(r"[(（【]|[)）】]|…+|\.{3,}|[^\s(（【)）】…]+", text):
            if piece in "(（【":
                if depth == 0:
                    grp += 1
                depth += 1
            elif piece in ")）】":
                if depth == 0:  # 一面开头的闭括号：前面的字都是从上一面涂过来的
                    grp += 1
                    for t in out:
                        if t["kind"] == "word":
                            t["kind"], t["grp"] = "del", grp
                else:
                    depth -= 1
            elif piece[0] in "….":
                if depth == 0:
                    out.append({"w": UNC, "bp": bp, "ln": ln, "kind": "unc", "ins": ins, "star": False, "grp": 0})
            else:
                w = clean_word(piece)
                if not w or re.search(r"\d", w):
                    continue
                out.append({"w": w, "bp": bp, "ln": ln, "kind": "del" if depth else "word", "ins": ins,
                            "star": "*" in piece, "grp": grp if depth else 0})

    for w, bp, ln in words:
        if w == UNC:
            if depth == 0:
                out.append({"w": UNC, "bp": bp, "ln": ln, "kind": "unc", "ins": False, "star": False, "grp": 0})
        elif w.startswith("[INSERT: "):
            push(w[len("[INSERT: "):-1], bp, ln, True)
        else:
            push(w, bp, ln, False)
    return out


def split_sides(tok):
    """和 guanglu_gold.split_sides 同一套切法，只是每个词留着 (词, 书页, 行)。"""
    sides, cur, words = [], None, []
    for t in tok:
        m = gg.FOLIO.fullmatch(gg.NOTE.sub("", t[0]).rstrip(",."))
        if m:
            left, right = m.group(1), m.group(2)
            if cur is None:
                cur = left
            elif left != cur:
                cur = f"{cur}+{left}"
            sides.append((cur, words))
            cur, words = right, []
            continue
        words.append(t)
    sides.append((cur, words))
    return [s for s in sides if s[1]]


def load_faces(final_dir=G_DIR / "final", notes_file=G_DIR / "notes" / "notes.jsonl", pairs=PAIRS):
    """[{vol, ce, side, page_1969, split, ok, flags, label, toks}]，顺序和 pairs.csv 一样。"""
    rows = list(csv.DictReader(open(pairs, encoding="utf-8-sig")))
    notes = load_notes(notes_file)
    faces = []
    for vol in (1, 2):
        pages = gg.load_pages(final_dir, vol)
        if not pages:
            continue
        # 识别稿没按书上分行的页（整段挤成一行），这些页上的"第几行"不准
        LONG_LINE_PAGES.update((vol, bp) for bp, lines in pages if any(len(" ".join(l)) > LONG_LINE for l in lines))
        tok, _ = gg.apply_notes(gg.tokens(pages), notes, vol, [])
        for sid, words in split_sides(tok):
            faces.append({"vol": vol, "side": sid, "words": words})
    if len(faces) != len(rows):
        raise SystemExit(f"切出来 {len(faces)} 面，pairs.csv 里 {len(rows)} 面，对不上；先重跑 guanglu_gold.py")
    for f, r in zip(faces, rows):
        if str(f["vol"]) != r["vol"] or f["side"] != r["side"]:
            raise SystemExit(f"面的顺序和 pairs.csv 对不上：{f['vol']}_{f['side']} ≠ {r['vol']}_{r['side']}")
        f.update(ce=r["ce"], page_1969=r["page_1969"], split=r["split"], ok=r["ok"], flags=r["flags"],
                 label=r["label"], toks=face_tokens(f.pop("words")))
    return faces


def label_clean(label):
    """标签去掉占位符以后的词（涂掉的拿掉，后加的留着，残缺拿掉），给测试对账用。"""
    out, stack = [], []
    for t in re.findall(r"\[(?:DEL2?|INSERT|PASTE): |\[DEL\]|\[UNCLEAR\]|\[PASTE\]|\]|[^\s\[\]]+", label):
        if t.endswith(": "):
            stack.append("del" if t.startswith("[DEL") else "keep")
        elif t in ("[DEL]", UNC, "[PASTE]"):
            continue
        elif t == "]":
            if stack:
                stack.pop()
        elif "del" not in stack:
            w = clean_word(t)
            if w:
                out.append(w)
    return out


# ---------- 逐词比对 ----------

# 老满文和新满文的几种写法差别，换成同一种再比（制作人 2026-11-30 定这几种只是写法，算写法差别；规则怎么写是 Claude 定的）：
# 词头 ui = wei、词头 uwe = we（uile/weile、uwesihun/wesihun）；siy、si 后跟元音 = š（siyun/šun、bosiome/bošome）；
# b 前面的 m = n（gisumbe/gisun be）
SPELL = [(re.compile(r"^uwe"), "we"), (re.compile(r"^ui"), "wei"), (re.compile(r"siy?(?=[aeouū])"), "š"),
         (re.compile(r"m(?=b)"), "n")]


@lru_cache(maxsize=None)
def minor_key(w):
    for pat, rep in SPELL:
        w = pat.sub(rep, w)
    return w.translate(MINOR)


def minor_eq(a, b):
    return minor_key(a) == minor_key(b)


# ---------- 一个词换成另一个词：是写法不同，还是改了词（2026-12-01 加，制作人说乾隆本和原档的差别大多是拼写，要和改动分开；规则 Claude 定） ----------

ALLOMORPH = {frozenset({"i", "ni"})}  # 同一个词尾的两种形式
LONE_GEN = {"i", "ni"}  # 一边多出、一边没有的单独一个领格 i：和连写的领格 i 一样，意思不变，算写法差别（Claude 定）

_LEX = {"ix": None, "tried": False}


def set_lexicon(ix):
    """测试用：换成自造的小词典（tr_card.Index）。"""
    _LEX["ix"], _LEX["tried"] = ix, True
    _LEX.pop("alias", None)
    spell_eq.cache_clear()


def lexicon():
    if not _LEX["tried"]:
        _LEX["tried"] = True
        try:
            import tr_card
            entries = [json.loads(ln) for ln in (tr_card.XMH / "entries.jsonl").read_text(encoding="utf-8").splitlines()]
            _LEX["ix"] = tr_card.Index(entries, tr_card.load_suffixes())
        except (OSError, ImportError):  # 词典不在（比如别的电脑上跑测试）：只按写法规则判
            _LEX["ix"] = None
    return _LEX["ix"]


def norm_spell(w):
    """抹平写法：SPELL 几条、小差别几组，另把 iy+元音 当 i+元音（miyoocan = miocan），重写的字母并成一个（moo = mo、uttala = utala）。"""
    w = re.sub(r"(?<=[aeiouū])mbu", "bu", w.replace(" ", ""))  # 老写法 -mbu- = -bu-（wasimbubi = wasibufi），要在 SPELL 的 m→n 前
    for pat, rep in SPELL:
        w = pat.sub(rep, w)
    w = re.sub(r"(?<=i)y(?=[aeiouū])", "", w).translate(MINOR)
    return re.sub(r"(.)\1+", r"\1", w)


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


ALIAS_RE = re.compile(r"^同\s*([a-zšžū' ]+?)\s*(?:[。，,.；;]|$)")


def alias():
    """词典里写着"同 X"的词头（imisun 同 umiyesun、burlambi 同 burulambi）：词典自己说是同一个词的另一种写法。"""
    if "alias" not in _LEX:
        import tr_card
        ix, al, old = lexicon(), {}, set()
        for e in (ix.entries if ix else []):
            d = tr_card.definition(e["senses"][0]) if e.get("senses") and e.get("head") else ""
            m = ALIAS_RE.match(d)
            if m and m.group(1) != e["head"]:
                al.setdefault(e["head"], m.group(1))
            if d.startswith("〈旧〉"):  # 词典标了"旧"的词头（babi）：是别的词的旧写法，不当一个独立的词
                old.add(e["head"])
        _LEX["alias"], _LEX["old"] = al, old
    return _LEX["alias"]


def keys1(x, depth=0):
    """一个词的读法：{(词头, 词尾的样子)}。词头按"同 X"换成正式的那个；词尾元音抹掉（-hakū = -hokū、-ha = -he）。"""
    ix = lexicon()
    cs = ix.analyze(x) or tuple((tuple(c["split"].split("-")), (), c["head"], "") for c in ix.old_cands(x, set()))
    al, out = alias(), set()
    for parts, _, head, _ in cs:
        if head in _LEX["old"]:
            continue
        suf = tuple(re.sub(r"[aeiouū]", "V", s) for s in parts[1:])
        h = head
        for _ in range(3):
            h = al.get(h, h)
        out.add((h, suf))
        if not suf and head in al and depth == 0:  # 整词就是"同 X"：X 本身怎么切也算（abide 同 aibide = aibi-de）
            out |= {(hh, ss) for hh, ss in keys1(al[head], 1)}
    return out


def keys(w):
    """多个词的：每个词都查得到才算，各词的读法排成一串（最多取 25 种）。"""
    if lexicon() is None:
        return set()
    out = {()}
    for x in w.split():
        k = keys1(x)
        if not k:
            return set()
        out = {o + (y,) for o in out for y in k}
        if len(out) > 25:
            out = set(sorted(out)[:25])
    return out


@lru_cache(maxsize=None)
def spell_eq(a, b):
    """原档 a、乾隆本 b 是不是同一个词的两种写法。
    抹平写法后一样 → 是。两边都是词典里的词：同一个词头（词典写着"同 X"的也算）、词尾也一样才是（ohokū/ohakū、imisun/umiyesun、
    burlame/burulame）；词头不同（amba/amban、donjirakū/tucirakū）或加了、换了词尾（wabuha/waha 被殺/殺、isabi/isabufi）算改动。
    只有一边是词典里的词：另一边多半是它的老写法，短词只许差一个字母、六个字母以上的差两个（julegi/julergi；esen/ere 不算）。
    两边都查不到（多是人名地名的音译）：差一两个字母以内算（guwangnin i/guwangning ni）。"""
    if frozenset({a, b}) in ALLOMORPH:
        return True
    lo, hi = sorted((a, b), key=len)
    if hi == lo + "i" and len(lo) > 2:  # 只差一个连写的领格 i（hūrhai/hūrha、ulai/ula）：意思不变，算写法差别（Claude 定）
        return True
    na, nb = norm_spell(a), norm_spell(b)
    if na == nb:
        return True
    d, n = lev(na, nb), max(len(na), len(nb))
    ka, kb = keys(a), keys(b)
    if ka and kb:
        return bool(ka & kb) and d <= 3
    if ka or kb:
        return d <= (2 if n >= 6 else 1)
    return d <= max(1, n // 5)


def word_cost(a, b):
    if a == b:
        return 0.0, "same"
    if minor_eq(a, b):
        return W_MINOR, "minor"
    return W_FULL, "sub"


def align(g, q):
    """g：广禄本词（UNC 是残缺），q：乾隆本词（GAP 是缺文）。半全局：q 两头多出来的不算（记作 q_edge）。
    返回 (加权差别（不含残缺、缺文处）, 操作表)；操作 (类型, [g 下标], [q 下标])，下标都是相对 g、q 的。"""
    n, m = len(g), len(q)
    INF = float("inf")
    D = [[INF] * (m + 1) for _ in range(n + 1)]
    P = [[None] * (m + 1) for _ in range(n + 1)]
    D[0] = [0.0] * (m + 1)
    for j in range(m):
        P[0][j + 1] = (0, j, "q_edge")
    for i in range(n + 1):
        Di = D[i]
        for j in range(m + 1):
            c = Di[j]
            if c == INF:
                continue
            gi = g[i] if i < n else None
            qj = q[j] if j < m else None
            cand = []
            if gi == UNC:
                cand.append((i + 1, j, c, "unc_skip"))
                if qj is not None and qj != GAP:
                    cand.append((i, j + 1, c + DP_UNC, "unc_absorb"))
            elif qj == GAP:
                cand.append((i, j + 1, c, "gap_skip"))
                if gi is not None:
                    cand.append((i + 1, j, c + DP_GAP, "gap_absorb"))
            else:
                if gi is not None and qj is not None:
                    w, op = word_cost(gi, qj)
                    cand.append((i + 1, j + 1, c + w, op))
                    if i + 1 < n and g[i + 1] != UNC and minor_eq(gi + g[i + 1], qj):
                        cand.append((i + 2, j + 1, c + W_MINOR, "merge"))
                    if j + 1 < m and q[j + 1] != GAP and minor_eq(gi, qj + q[j + 1]):
                        cand.append((i + 1, j + 2, c + W_MINOR, "split"))
                if gi is not None:
                    cand.append((i + 1, j, c + W_FULL, "g_only"))
                if qj is not None:
                    edge = i == n
                    cand.append((i, j + 1, c + (0.0 if edge else W_FULL), "q_edge" if edge else "q_only"))
            for ii, jj, cost, op in cand:
                if cost < D[ii][jj]:
                    D[ii][jj] = cost
                    P[ii][jj] = (i, j, op)
    i, j = n, m  # 末尾多出来的乾隆本词已经由 q_edge 免费走完
    ops = []
    while P[i][j] is not None:
        pi, pj, op = P[i][j]
        ops.append((op, list(range(pi, i)), list(range(pj, j))))
        i, j = pi, pj
    ops.reverse()
    return sum(OP_W.get(op, 0.0) for op, _, _ in ops), ops


def join_runs(ops, cost, words, ql):
    """连着的一段改动，两边的词拼起来比：拼起来写法一样或只差一个字母，整段并成一条写法差别
    （emu dubei/emdubei、baba de/ba bade、salibuha akū/salibuhakū；2026-12-01 加，Claude 定）。"""
    out, k = [], 0
    while k < len(ops):
        if ops[k][0] not in FULL_OPS:
            out.append(ops[k])
            k += 1
            continue
        j = k
        while j < len(ops) and ops[j][0] in FULL_OPS:
            j += 1
        run = ops[k:j]
        gi = [i for _, g, _ in run for i in g]
        qj = [i for _, _, q in run for i in q]
        a = norm_spell("".join(words[i] for i in gi))
        b = norm_spell("".join(ql.toks[i][0] for i in qj))
        if len(run) >= 2 and gi and qj and (a == b or (min(len(a), len(b)) >= 6 and lev(a, b) <= 1)):
            cost -= sum(OP_W[op] for op, _, _ in run) - W_MINOR
            out.append(("spell", gi, qj))
        else:
            out += run
        k = j
    return out, cost


def compare_face(face, ql, top=3):
    seq = [t for t in face["toks"] if t["kind"] in ("word", "unc")]
    words = [t["w"] for t in seq]
    plain = [w for w in words if w != UNC]
    res = {"seq": seq, "cands": [], "best": None}
    if not plain:
        return res
    for votes, a, z in ql.candidates(plain, top):
        lo, hi = max(0, a - WIDEN), min(len(ql.toks), z + WIDEN)
        cost, ops = align(words, [w for w, _, _ in ql.toks[lo:hi]])
        ops = [(op, gi, [lo + k for k in qj]) for op, gi, qj in ops]  # 乾隆本下标换成全文的
        # 对齐以后再看每个替换：同一个词的两种写法改记 spell，按写法差别计分（查词典慢，所以不放进对齐里算）
        ops = [("spell" if (op == "sub" and spell_eq(words[gi[0]], ql.toks[qj[0]][0]))
                 or (op in ("g_only", "q_only") and (words[gi[0]] if gi else ql.toks[qj[0]][0]) in LONE_GEN) else op, gi, qj)
               for op, gi, qj in ops]
        cost -= (W_FULL - W_MINOR) * sum(op == "spell" for op, _, _ in ops)
        ops, cost = join_runs(ops, cost, words, ql)
        absorbed = sum(len(gi) for op, gi, _ in ops if op == "gap_absorb")
        compared = len(plain) - absorbed
        sim = max(0.0, 1 - cost / compared) if compared > 0 else 0.0
        cand = {"votes": votes, "start": a, "cost": cost, "ops": ops, "sim": sim, "compared": compared, "absorbed": absorbed}
        res["cands"].append(cand)
        if res["best"] is None or sim > res["best"]["sim"]:
            res["best"] = cand
    return res


FULL_OPS = {"sub", "g_only", "q_only"}
SILENT = {"same", "q_edge", "unc_skip", "gap_skip"}
RUNS = {"full", "unc_absorb", "gap_absorb"}  # 连着的这几类并成一条


def entries_of(face, res, ql):
    """操作表 → 异文条目（连着的改动并成一条），再看涂掉的字乾隆本收没收。
    每条：kind、ops、g（seq 下标）、q（乾隆本全文下标）、g_at（落在广禄本第几个词前）、q_at（乾隆本落点）。"""
    ops = res["best"]["ops"]
    out, run, gpos, qpos, q_of_g = [], None, 0, None, {}
    for op, gi, qj in ops:
        if qpos is None:
            qpos = qj[0] if qj else None
        q_of_g.setdefault(gpos, qpos)
        if op in SILENT:
            run = None
        else:
            kind = "full" if op in FULL_OPS else op
            if run is not None and run["kind"] == kind and kind in RUNS:
                run["ops"].append(op)
                run["g"] += gi
                run["q"] += qj
            else:
                e = {"kind": kind, "ops": [op], "g": list(gi), "q": list(qj), "g_at": gpos, "q_at": qpos}
                out.append(e)
                run = e
        gpos += len(gi)
        if qj:
            qpos = qj[-1] + 1
    q_of_g.setdefault(gpos, qpos)
    # 涂掉的字：按段收拢，落在后面第一个照常比的词前面
    dels, pos = {}, 0
    for t in face["toks"]:
        if t["kind"] in ("word", "unc"):
            pos += 1
        elif t["kind"] == "del":
            d = dels.setdefault(t["grp"], {"words": [], "toks": [], "at": pos, "hit": []})
            d["words"].append(t["w"])
            d["toks"].append(t)
    for d in dels.values():
        d["status"] = "没收"
        for e in out:
            if e["kind"] == "full" and set(e["ops"]) == {"q_only"} and e["g_at"] == d["at"]:
                qw = [ql.toks[k][0] for k in e["q"]]
                if sum(1 for w in d["words"] if any(minor_eq(w, x) for x in qw)) * 2 >= len(d["words"]):
                    d["status"], d["hit"] = "照收，就在原处", e["q"]
                    e["kind"], e["del"] = "del_kept", d
                    break
        if d["status"] == "没收":
            anchor = q_of_g.get(d["at"])
            if anchor is not None:
                span = range(max(0, anchor - len(d["words"]) - 10), min(len(ql.toks), anchor + len(d["words"]) + 10))
                near = [ql.toks[k][0] for k in span]
                hit = sum(1 for w in d["words"] if len(w) > 2 and any(minor_eq(w, x) for x in near))
                if len(d["words"]) >= 2 and hit * 2 >= len(d["words"]):
                    d["status"] = "附近有同样的字（不一定是照抄）"
            out.append({"kind": "del_info", "ops": [], "g": [], "q": [], "g_at": d["at"], "q_at": anchor, "del": d})
    out.sort(key=lambda e: (e["g_at"], 1 if e["kind"] == "del_info" else 0))
    return out, dels


KIND_NAME = {"full": "改动", "minor": "写法差别", "spell": "写法差别", "merge": "写法差别", "split": "写法差别", "unc_absorb": "不计分",
             "gap_absorb": "不计分", "del_kept": "涂掉的字·收了"}


def kind_name(e):
    if e["kind"] == "del_info":
        return "涂掉的字·没收" if e["del"]["status"] == "没收" else "涂掉的字·收了"
    return KIND_NAME[e["kind"]]

FULL_SUB = {frozenset({"q_only"}): "乾隆本多出", frozenset({"g_only"}): "乾隆本没有", frozenset({"sub"}): "替换"}
SUB_NAME = {"minor": "拼法（固定几组字母）", "spell": "写法不同（查词典判的）", "merge": "连写分写（广禄本分写）", "split": "连写分写（广禄本连写）",
            "unc_absorb": "广禄本残缺处，乾隆本有字", "gap_absorb": "乾隆本标了缺文（---），广禄本有字",
            "del_kept": "涂掉的字，乾隆本照收"}


MOVE_MIN, MOVE_SIM, MOVE_NEAR = 4, 0.6, 3000


def find_moved(e, seq, ql):
    """广禄本连着 MOVE_MIN 个词以上乾隆本在原处没有：在原处前后 MOVE_NEAR 词（几页）以内再找，
    找到相似度 ≥ MOVE_SIM 的另一处就算挪了位置（Claude 定；短句全书到处都有，所以不在全书找）。"""
    words = [seq[i]["w"] for i in e["g"] if seq[i]["w"] != UNC]
    if len(words) < MOVE_MIN or set(e["ops"]) == {"sub"}:
        return None
    here = set(e["q"]) | ({e["q_at"]} if e["q_at"] is not None else set())
    if not here:
        return None
    mid = min(here)
    for votes, a, z in ql.candidates(words, 10):
        lo, hi = max(0, a - 10), min(len(ql.toks), z + 10)
        if abs(a - mid) > MOVE_NEAR or any(lo - 20 <= k <= hi + 20 for k in here):
            continue
        cost, ops = align(words, [w for w, _, _ in ql.toks[lo:hi]])
        sim = 1 - cost / len(words)
        if sim >= MOVE_SIM:
            first = next(qj[0] for op, _, qj in ops if qj and op != "q_edge") + lo
            return sim, first
    return None


def subtype(e):
    if e["kind"] == "full":
        if e.get("moved"):
            return "乾隆本可能挪了位置"
        return FULL_SUB.get(frozenset(e["ops"]), "替换加增删")
    if e["kind"] == "del_info":
        return "涂掉的字，乾隆本" + e["del"]["status"]
    return SUB_NAME[e["kind"]]


def weight(e):
    if e["kind"] in ("full", "del_kept"):
        return W_FULL * len(e["ops"])
    if e["kind"] in ("minor", "spell", "merge", "split"):
        return W_MINOR
    return 0.0


CTX = 6


def make_entry(face, row, e, seq, ql):
    words = [x["w"] for x in seq]
    if e["g"]:
        a, z = e["g"][0], e["g"][-1] + 1
        t = seq[a]
    else:
        a = z = e["g_at"]
        t = e["del"]["toks"][0] if e.get("del") else seq[max(0, min(a - 1, len(seq) - 1))]
    g_text = " ".join(words[a:z])
    if e.get("del"):
        g_text = "（涂掉的）" + " ".join(e["del"]["words"])
    qk = e["q"] or (e["del"]["hit"] if e.get("del") else [])
    qa = qk[0] if qk else e["q_at"]
    qz = qk[-1] + 1 if qk else qa
    q_text = " ".join(ql.toks[k][0] for k in range(qa, qz)) if qk else ""
    notes = []
    if any(seq[i]["star"] for i in e["g"]):
        notes.append("广禄本这里标了 *（老满文写法特殊）")
    if any(seq[i]["ins"] for i in e["g"]):
        notes.append("广禄本这里是后加的字")
    whys = sorted({ql.toks[k][1] for k in range(qa, qz) if ql.toks[k][1]}) if qk else []
    if whys:
        notes.append("乾隆本这里不确定：" + "、".join(whys))
    if not e["g"] and not e.get("del"):
        notes.append("广禄本行号是前一个词所在的行")
    if e.get("moved"):
        sim, k = e["moved"]
        loc, vol, page, ln = ql.where(k)
        notes.append(f"乾隆本在 {fmt_loc(vol, page, ln)}（行号 {loc}）有这段，相似度 {sim:.0%}")
    if (face["vol"], t["bp"]) in LONG_LINE_PAGES:
        notes.append("这一页识别稿没按书上分行，行号不准，照上下文的字找")
    if qa is None:
        q_where, q_loc, q_ctx = "", "", ("", "", "")
    else:
        loc, vol, page, ln = ql.where(min(qa, len(ql.toks) - 1))
        q_where, q_loc = fmt_loc(vol, page, ln), loc
        q_ctx = (" ".join(w for w, _, _ in ql.toks[max(0, qa - CTX):qa]), q_text,
                 " ".join(w for w, _, _ in ql.toks[qz:qz + CTX]))
    return {"编号": 0, "册": face["vol"], "档册": face["ce"], "面": face["side"], "1969页": face["page_1969"],
            "广禄书页": t["bp"], "广禄行": t["ln"], "乾隆本位置": q_where, "乾隆行号": q_loc,
            "广禄本": g_text, "乾隆本": q_text, "差别": kind_name(e), "细类": subtype(e), "权重": weight(e),
            "备注": "；".join(notes), "面分级": row["分级"], "训练/验证": row["训练/验证"],
            "_g": (" ".join(words[max(0, a - CTX):a]), g_text, " ".join(words[z:z + CTX])), "_q": q_ctx}


def char_pair(a, b):
    """两个词只差一处时，差的是哪两个字母（给调权重用）。"""
    ops = [o for o in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if o[0] != "equal"]
    if len(ops) != 1:
        return None
    _, i1, i2, j1, j2 = ops[0]
    return f"{a[i1:i2] or '∅'}→{b[j1:j2] or '∅'}"


def located(best, cands):
    """位置找得准：指纹票数够多，而且比别处的候选高出一截（Claude 定：≥ VOTE_MIN 且 ≥ 别处的 VOTE_RATIO 倍）。
    离得近（NEAR 词以内）的候选多半是同一段被乾隆本拆开、挪了几句，不算别处。"""
    other = max((c["votes"] for c in cands if c is not best and abs(c["start"] - best["start"]) > NEAR), default=0)
    return best["votes"] >= VOTE_MIN and best["votes"] >= VOTE_RATIO * other


def grade(sim, compared, found):
    if compared < MIN_WORDS:
        return "C"
    if sim >= A_SIM:
        return "A"
    return "B" if sim >= C_SIM or found else "C"


def build(ql, faces):
    entries, rows, pairs = [], [], Counter()
    for face in faces:
        res = compare_face(face, ql)
        seq = res["seq"]
        plain_n = sum(1 for t in seq if t["kind"] == "word")
        row = {"册": face["vol"], "档册": face["ce"], "面": face["side"], "1969页": face["page_1969"],
               "训练/验证": {"train": "训练", "val": "验证"}.get(face["split"], ""),
               "配对": "配上" if face["ok"] else "没配上", "配对备注": face["flags"],
               "广禄词数": plain_n, "比上的词数": "", "指纹票数": "", "乾隆本起": "", "乾隆本止": "", "乾隆行号起": "", "乾隆行号止": "",
               "相似度": "", "分级": "C", "改动条数": 0, "改动词数": 0, "写法差别": 0, "不计分": 0,
               "涂掉的字段数": 0, "涂掉的字乾隆本照收": 0, "后加的字": sum(1 for t in seq if t["ins"]),
               "后加的字乾隆本有": 0, "说明": ""}
        best = res["best"]
        note = []
        if best is None:
            note.append("乾隆本里找不到候选" if plain_n else "这一面没有能比的字")
        else:
            qpos = [k for _, _, qj in best["ops"] for k in qj]
            if qpos:
                a, z = ql.where(min(qpos)), ql.where(max(qpos))
                row.update({"乾隆本起": fmt_loc(*a[1:]), "乾隆本止": fmt_loc(*z[1:]), "乾隆行号起": a[0], "乾隆行号止": z[0]})
            row["比上的词数"] = best["compared"]
            row["指纹票数"] = f"{best['votes']}/" + "/".join(str(c["votes"]) for c in res["cands"] if c is not best)
            row["相似度"] = f"{best['sim']:.3f}"
            found = located(best, res["cands"])
            row["分级"] = grade(best["sim"], best["compared"], found)
            if best["compared"] < MIN_WORDS:
                note.append(f"参与比对的词只有 {best['compared']} 个，太短对不准")
            elif row["分级"] == "C":
                note.append(f"最像的一段相似度只有 {best['sim']:.0%}，指纹票数也不突出，算找不到")
            elif best["sim"] < C_SIM:
                note.append("位置找得准，但相似度不到一半：乾隆本这段改动很大，或者这一面在乾隆本里拆到了几处")
            if best["absorbed"]:
                note.append(f"有 {best['absorbed']} 个词落在乾隆本标缺文（---）的地方，没算分")
            others = [c["sim"] for c in res["cands"] if c is not best]
            if others and row["分级"] != "C" and best["sim"] - max(others) < 0.1:
                note.append(f"第二像的一处相似度 {max(others):.0%}，差得不多，对齐要人看")
            for op, gi, qj in best["ops"]:
                if op in ("same", "minor", "spell", "merge", "split"):
                    row["后加的字乾隆本有"] += sum(1 for i in gi if seq[i]["ins"])
                if op == "sub" and row["分级"] != "C":
                    p = char_pair(seq[gi[0]]["w"], ql.toks[qj[0]][0])
                    if p:
                        pairs[p] += 1
        row["说明"] = "；".join(note)
        if row["分级"] != "C":
            es, dels = entries_of(face, res, ql)
            row["涂掉的字段数"] = len(dels)
            for e in es:
                if e["kind"] == "full":
                    e["moved"] = find_moved(e, seq, ql)
                k = kind_name(e)
                if k == "改动":
                    row["改动条数"] += 1
                    row["改动词数"] += len(e["ops"])
                elif k in ("写法差别", "不计分"):
                    row[k] += 1
                elif e["kind"] == "del_kept":
                    row["涂掉的字乾隆本照收"] += 1
                entries.append(make_entry(face, row, e, seq, ql))
        rows.append(row)
    for k, e in enumerate(entries, 1):
        e["编号"] = k
    return entries, rows, pairs


# ---------- 输出 ----------

E_COLS = ["编号", "册", "档册", "面", "1969页", "广禄书页", "广禄行", "乾隆本位置", "乾隆行号", "广禄本", "乾隆本",
          "差别", "细类", "权重", "备注", "面分级", "训练/验证"]


def write_csv(path, rows, cols):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def summary(entries, rows, pairs):
    grade = Counter(r["分级"] for r in rows)
    ok_rows = [r for r in rows if r["配对"] == "配上"]
    g_ok = Counter(r["分级"] for r in ok_rows)
    kinds = Counter((e["差别"], e["细类"]) for e in entries)
    L = [f"广禄本共 {len(rows)} 面：A {grade['A']}、B {grade['B']}、C {grade['C']}。",
         f"其中和 1969 版照片配上的 {len(ok_rows)} 面：A {g_ok['A']}、B {g_ok['B']}、C {g_ok['C']}。",
         f"异文 {len(entries)} 条：", *[f"  {k[0]}·{k[1]}：{v}" for k, v in kinds.most_common()],
         "", "改动里的替换，两个词只差一处时差的是哪两个字母（前 15 种，给调权重用）："]
    L += [f"  {p}：{n}" for p, n in pairs.most_common(15)]
    return "\n".join(L)


PAGE = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>广禄本对乾隆本 · 第一份异文清单</title>
<style>
:root{--bg:#fbfaf7;--fg:#222;--mut:#6b6b6b;--line:#e3e0d8;--full:#b3261e;--minor:#2f6f9f;--del:#7a4fa0;--skip:#888}
body{margin:0;font:14px/1.6 "Microsoft YaHei","PingFang SC",sans-serif;background:var(--bg);color:var(--fg)}
header{padding:20px 28px 8px}h1{font-size:20px;margin:0 0 6px}.mut{color:var(--mut)}
.sum{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}.card{background:#fff;border:1px solid var(--line);border-radius:8px;padding:8px 14px}
.card b{font-size:18px;display:block}
nav{padding:0 28px;border-bottom:1px solid var(--line)}nav button{border:0;background:none;padding:10px 14px;font:inherit;cursor:pointer;color:var(--mut)}
nav button.on{color:var(--fg);border-bottom:2px solid var(--fg)}
.bar{padding:12px 28px;display:flex;gap:16px;flex-wrap:wrap;align-items:center;position:sticky;top:0;background:var(--bg);z-index:2;border-bottom:1px solid var(--line)}
.bar label{white-space:nowrap}input[type=search]{padding:4px 8px;width:220px}
table{border-collapse:collapse;width:100%;background:#fff}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f3f1ec;position:sticky;top:49px;font-weight:600}td.t{font-family:Consolas,"Courier New",monospace;font-size:13px}
mark{background:#fde68a;padding:0 2px}.k-改动{color:var(--full)}.k-写法差别{color:var(--minor)}.k-涂掉的字·收了,.k-涂掉的字·没收{color:var(--del)}.k-不计分{color:var(--skip)}
.wrap{padding:0 28px 40px}.g-A{color:#2e7d32}.g-B{color:#b26a00}.g-C{color:#b3261e}.small{font-size:12px}
</style>
<header><h1>广禄本对乾隆本 · 第一份异文清单</h1>
<div class="mut">广禄、李学智《清太祖朝老满文原档》两册（荒字档、昃字档）对 MANROTO 乾隆本《满文老档》。只在本机看，不外传（广禄本在版权期）。</div>
<div class="sum" id="sum"></div>
<div class="mut small">权重：写法差别（t/d、k/g/h、o/u/ū、a/e、s/š、b/p、b/f，ui/wei、uwe/we、si/š、b 前 m/n，连写分写也算）0.15；别的替换、整词增删每词 1.0；残缺处和乾隆本缺文处不计分。
相似度 = 1 − 加权差别 ÷ 参与比对的广禄本词数。A ≥ 90%，B &lt; 90%，C 是乾隆本里找不到。广禄本"行"= 那一书页上拉丁字那一层数第几行。</div>
</header>
<nav><button class="on" data-tab="list">异文清单</button><button data-tab="faces">每面分级</button></nav>
<section id="list">
<div class="bar"><span id="kinds"></span>
<label>档册 <select id="ce"><option value="">全部</option><option>荒字</option><option>昃字</option></select></label>
<label>面分级 <select id="grade"><option value="">全部</option><option>A</option><option>B</option></select></label>
<input type="search" id="q" placeholder="搜字、面号（如 3a）、细类"><span class="mut" id="cnt"></span></div>
<div class="wrap"><table><thead><tr><th>编号</th><th>广禄本在哪</th><th>广禄本</th><th>乾隆本</th><th>乾隆本在哪</th><th>差别</th><th>备注</th></tr></thead><tbody id="tb"></tbody></table></div>
</section>
<section id="faces" hidden><div class="wrap" style="padding-top:12px"><table><thead><tr id="fh"></tr></thead><tbody id="fb"></tbody></table></div></section>
<script>
const E=__ENTRIES__, F=__FACES__, S=__SUM__;
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
document.getElementById("sum").innerHTML=S.map(([k,v])=>`<div class="card"><b>${esc(v)}</b>${esc(k)}</div>`).join("");
const KINDS=["改动","涂掉的字·收了","涂掉的字·没收","写法差别","不计分"], on=new Set(["改动","涂掉的字·收了"]);
document.getElementById("kinds").innerHTML=KINDS.map(k=>`<label class="k-${k}"><input type="checkbox" value="${k}" ${on.has(k)?"checked":""}> ${k} (${E.filter(e=>e["差别"]==k).length})</label>`).join(" ");
const ctx=c=>c&&c[1]!==undefined?`${esc(c[0])} <mark>${esc(c[1]||"〔无〕")}</mark> ${esc(c[2])}`:"";
function draw(){
 const ks=new Set([...document.querySelectorAll("#kinds input:checked")].map(x=>x.value));
 const ce=document.getElementById("ce").value, gr=document.getElementById("grade").value, q=document.getElementById("q").value.trim().toLowerCase();
 const rows=E.filter(e=>ks.has(e["差别"])&&(!ce||e["档册"]==ce)&&(!gr||e["面分级"]==gr)&&(!q||[e["面"],e["广禄本"],e["乾隆本"],e["细类"],e["备注"]].join(" ").toLowerCase().includes(q)));
 document.getElementById("cnt").textContent=`显示 ${rows.length} 条`;
 document.getElementById("tb").innerHTML=rows.map(e=>`<tr><td>${e["编号"]}</td>
 <td>第${e["册"]}册 ${esc(e["档册"])} 面 <b>${esc(e["面"])}</b><br><span class="small mut">1969 版第 ${esc(e["1969页"]||"—")} 页 · ${esc(e["训练/验证"])}</span><br>书第 ${e["广禄书页"]} 页第 ${e["广禄行"]} 行</td>
 <td class="t">${ctx(e["_g"])}</td><td class="t">${ctx(e["_q"])}</td>
 <td>${esc(e["乾隆本位置"])}<br><span class="small mut">行号 ${esc(e["乾隆行号"])}</span></td>
 <td class="k-${e["差别"]}"><b>${e["差别"]}</b><br><span class="small">${esc(e["细类"])}</span></td><td class="small">${esc(e["备注"])}</td></tr>`).join("");
}
document.querySelectorAll(".bar input,.bar select").forEach(x=>x.addEventListener("input",draw));draw();
const FC=Object.keys(F[0]);document.getElementById("fh").innerHTML=FC.map(c=>`<th>${esc(c)}</th>`).join("");
document.getElementById("fb").innerHTML=F.map(r=>`<tr>${FC.map(c=>`<td class="${c=="分级"?"g-"+r[c]:""}">${esc(r[c])}</td>`).join("")}</tr>`).join("");
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{document.querySelectorAll("nav button").forEach(x=>x.classList.toggle("on",x==b));
 document.getElementById("list").hidden=b.dataset.tab!="list";document.getElementById("faces").hidden=b.dataset.tab!="faces";});
</script></html>"""


def write_html(path, entries, rows):
    g = Counter(r["分级"] for r in rows)
    kinds = Counter(e["差别"] for e in entries)
    s = [("面（A 级）", g["A"]), ("面（B 级）", g["B"]), ("面（C 级，找不到）", g["C"]),
         ("条改动", kinds["改动"]), ("条涂掉的字乾隆本收了", kinds["涂掉的字·收了"]), ("条写法差别", kinds["写法差别"])]
    keep = E_COLS + ["_g", "_q"]
    data = [{k: e[k] for k in keep} for e in entries]
    dump = lambda x: json.dumps(x, ensure_ascii=False).replace("</", "<\\/")  # noqa: E731
    path.write_text(PAGE.replace("__ENTRIES__", dump(data)).replace("__FACES__", dump(rows)).replace("__SUM__", dump(s)),
                    encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    out.mkdir(parents=True, exist_ok=True)
    ql = Qianlong()
    faces = load_faces()
    entries, rows, pairs = build(ql, faces)
    write_csv(out / "异文清单.csv", entries, E_COLS)
    write_csv(out / "每面分级.csv", rows, list(rows[0]))
    write_html(out / "异文清单.html", entries, rows)
    text = summary(entries, rows, pairs)
    (out / "摘要.txt").write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"→ {out}")


if __name__ == "__main__":
    main()
