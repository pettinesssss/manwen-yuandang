"""每页查词卡（translation_flow.md 第 4 节）。

用法：python scripts/tr_card.py <转写文件>... [--no-man] [--out 目录]
  转写文件：一页原档的拉丁转写（穆麟德写法，v2_1.md 4.2），可带 [UNCLEAR] 这类占位符。卡名取文件名。
  --no-man：不用词典里出处《2·满》的例句（翻《荒字》《昃字》本身、考试时加，见 4.4）
  --pool 文件：另加的例句库（jsonl，每行 mnc、zh、src），可给多个：广禄本句对、本项目定稿句
输出：<out>/<卡名>.json（给检查脚本）和 <卡名>.md（交给模型的卡），默认 out = 05_translation/cards
"""
import argparse
import difflib
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xmh_parse import to_mollendorff  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
XMH = ROOT / "05_translation" / "xmh"
MANROTO = ROOT / "00_raw_sources" / "MANROTO.txt"
LEXICON = ROOT / "05_translation" / "glossary" / "lexicon.json"  # 5.6 已定的默认义：{"义项编号": "说明"}
WORD = re.compile(r"[a-zūšž']+")

# 词典的附录里没列（或认字时被吞掉）、原档常见的词尾（Claude 定）
EXTRA = {"end": ["tala", "tele", "tolo", "mbihe", "mbime", "mbifi", "mbihebi",   # 直到；过去持续；并列连用
                 "hokū", "hakūbi", "hekūbi", "hokūbi"],                       # 没有……了
         "mid": ["ndu"],                                                        # 一齐做
         "deriv": ["ku", "kū"]}                                                 # 构成工具名词（附录里被 -kini 吞掉了）
# 老满文和新满文之间正常的拼法差别，同 v2_1.md 第 4 步
GROUPS = ["td", "kgh", "ouū", "ae", "sš", "bp"]
ALT = {c: g.replace(c, "") for g in GROUPS for c in g}
# 老满文写法换成新满文再查（2026-12-01 加，规则 Claude 定）。前四条同 ql_align.SPELL（v2_1.md 第 4 步）：
# uile=weile、uwesihun=wesihun、siun/siyun=šun、hecembe=hecen be；末一条是副动词 -bi=-fi（genebi=genefi）
OLD_SPELL = [(re.compile(r"^uwe"), "we"), (re.compile(r"^ui"), "wei"), (re.compile(r"siy?(?=[aeouū])"), "š"),
             (re.compile(r"m(?=b)"), "n"), (re.compile(r"(?<=..[^m])bi$"), "fi")]
OLD_MAX = 2            # 每个词最多列几种老写法切法
SPLIT_EVEN_IF_HEAD = {"de", "be"}  # 整词是词头也照样拆出的格助词：bade 既是连词"尚且"，也常是 ba + de（Claude 定）
MAX_CANDS = 5          # 每个词最多列几种切法
EX_PER_SENSE = 1       # 每个义项最多带几条例句（4.3；带 2 条时一张卡 5.8 万字，例句占八成，Claude 定改成 1）
EX_PER_SENT = 3        # 每句找几条相似例句（Claude 定，考试时调）
EX_PER_PAGE = 24       # 一页最多几条相似例句（Claude 定，考试时调）
SRC_RANK = {2: 0, 1: 1, 48: 2}  # 例句出处优先：《2·满》《1·实》《48·档》，其余在后


ROMAN = {r: i + 1 for i, r in enumerate(["I", "II", "III", "IV", "V", "VI", "VII"])}
ROMAN.update({r: i + 1 for i, r in enumerate("ⅠⅡⅢⅣⅤⅥⅦ")})


def norm(s):
    return unicodedata.normalize("NFC", s.lower())


_SKEL = str.maketrans("dghouūešp", "tkkuuuasb")


def skel(w):
    """把小差别抹平（t/d、k/g/h、o/u/ū、a/e、s/š、b/p 各当一个字母），用来认"是不是同一句"。"""
    return w.translate(_SKEL)


def grams6(toks):
    sk = [skel(w) for w in toks]
    return {tuple(sk[i:i + 6]) for i in range(len(sk) - 5)}


# ---------- 词尾表（词典附录二，GPT 认的字） ----------

def load_suffixes(pages=(1029, 1030, 1031)):
    lines = []
    for n in pages:
        t = (XMH / "ocr" / f"p{n}.md").read_text(encoding="utf-8").partition("### 说明")[0]
        for ln in t.splitlines():
            ln = re.sub(r"^[MS]\|\s*", "", ln.strip()).replace("**", "").replace("〔?-〕", "-")
            if ln and not ln.startswith("###") and not re.fullmatch(r"[附录二满语常用加成分　\s]+", ln):
                lines.append(ln)
    out, cur = [], None
    for ln in lines:
        m = re.match(r"^(-[a-z']+(?:\s*/\s*-?[a-z']*)*)\s*(VII|VI|IV|V|III|II|I|Ⅶ|Ⅵ|Ⅳ|Ⅴ|Ⅲ|Ⅱ|Ⅰ)?(?![a-z])\s*(.*)$", ln)
        if m:
            cur = {"forms": [to_mollendorff(x.strip(" -")) for x in m[1].split("/") if x.strip(" -")],
                   "no": ROMAN.get(m[2], 0), "desc": m[3]}
            if not cur["no"] and any(s["forms"] == cur["forms"] for s in out):  # 书上两条 -ki 都没编号
                cur["no"] = sum(s["forms"] == cur["forms"] for s in out) + 1
            out.append(cur)
        elif cur:
            cur["desc"] = cur["desc"][:-1] + ln if cur["desc"].endswith("-") and ln[:1].islower() else cur["desc"] + ln
    for s in out:
        s["desc"] = to_mollendorff(s["desc"])
        d = s["desc"].split("：")[0]  # 只看头一句：认字时下一条的说明偶尔接在后面
        s["kind"] = ("deriv" if "构成" in d else "noun" if "格附加成分" in d or "复数" in d
                     else "mid" if "动词" in d and ("态附加" in d or "体附加" in d) else "end" if "动词" in d else "noun")
        s["id"] = "-" + "/-".join(s["forms"]) + (f"({s['no']})" if s["no"] else "")
    return out


# ---------- 索引 ----------

class Index:
    """词条库 + 词尾表 + 乾隆本词序列。所有查法都在这里，测试可以拿自造的小词表建。"""

    def __init__(self, entries, suffixes, manroto=None):
        self.entries = entries
        self.by_head, self.forms, self.verb_stems = defaultdict(list), defaultdict(list), defaultdict(list)
        self.phrases = defaultdict(list)
        for e in entries:
            h = e.get("head")
            if not h:
                continue
            if " " in h:
                ws = h.split()
                self.phrases[ws[0]].append((ws, e))
                continue
            self.by_head[h].append(e)
            if h.endswith("mbi") and len(h) > 3:
                self.verb_stems[h[:-3]].append(e)
            for f in self._expand(e):
                self.forms[f].append(e)
        self.suffixes = suffixes
        self.suf_by_kind = defaultdict(set)
        self.suf_desc = defaultdict(list)
        for s in suffixes:
            for f in s["forms"]:
                self.suf_by_kind[s["kind"]].add(f)
                self.suf_desc[f].append(s)
        for k, v in EXTRA.items():
            self.suf_by_kind[k].update(v)
        self.ends = sorted(self.suf_by_kind["end"], key=len, reverse=True)
        self.mids = sorted(self.suf_by_kind["mid"], key=len, reverse=True)
        self.nouns = sorted(self.suf_by_kind["noun"], key=len, reverse=True)
        self.derivs = sorted(self.suf_by_kind["deriv"], key=len, reverse=True)
        self.plurals = {f for s in suffixes if s["kind"] == "noun" and "复数" in s["desc"].split("：")[0] for f in s["forms"]}
        self.manroto = manroto or []
        self.analyze = lru_cache(maxsize=None)(self._analyze)

    @staticmethod
    def _expand(e):
        out, h = [], e["head"]
        for f in e.get("forms") or []:
            f = re.sub(r"^[-—–－−~～]+", "-", f.strip())
            if not f or f == "-":
                continue
            if f.startswith("-"):
                out.append((h[:-3] if h.endswith("mbi") else h) + f[1:])
                if len(f) > 4:
                    out.append(f[1:])
            else:
                out.append(f)
        return out

    def _analyze(self, tok):
        """一个词的切法：[(切开的几段, 每段词尾的类别, 词头, 怎么查到的)]，按可信程度排。
        词尾类别：end 动词词尾、mid 动词中缀（态、体）、noun 名词格和复数、deriv 派生。"""
        found, seen = [], set()

        def add(parts, kinds, head, how):
            if (tuple(parts), head) not in seen:
                seen.add((tuple(parts), head))
                found.append((list(parts), list(kinds), head, how))

        def verb(stem, tail, tk, depth=0):
            if stem in self.verb_stems:
                add([stem] + tail, tk, stem + "mbi", "动词")
            if stem in self.forms:  # 不规则形式再带词尾：jidere-ngge
                for e in self.forms[stem]:
                    add([stem] + tail, tk, e["head"], "变形")
            if depth < 2:
                for m in self.mids:
                    if stem.endswith(m) and len(stem) > len(m) + 1:
                        verb(stem[:-len(m)], [m] + tail, ["mid"] + tk, depth + 1)

        if tok in self.by_head:
            add([tok], [], tok, "词头")
        for e in self.forms.get(tok, []):
            add([tok], [], e["head"], "变形")
        for end in self.ends:
            if tok.endswith(end) and len(tok) > len(end):
                verb(tok[:-len(end)], [end], ["end"])
        for suf in self.nouns:
            if tok.endswith(suf) and len(tok) > len(suf):
                base = tok[:-len(suf)]
                # 整词就是词头时不再拆（jase 不拆成 ja-se），de、be 例外（bade = ba-de）
                if base in self.by_head and (tok not in self.by_head or suf in SPLIT_EVEN_IF_HEAD):
                    add([base, suf], ["noun"], base, "名词")
                if suf in self.plurals and tok not in self.by_head:  # 复数前丢了词干末的 n、i：hafasa = hafan-sa、juse = jui-se
                    for b2 in (base + "n", base + "i"):
                        if b2 in self.by_head:
                            add([b2, suf], ["noun"], b2, "复数")
                for end in self.ends:  # 动词形式再带格：genehe-de
                    if base.endswith(end) and len(base) > len(end):
                        verb(base[:-len(end)], [end, suf], ["end", "noun"])
        if not found:  # 派生：词根在词典里、派生词不在
            for suf in self.derivs:
                if tok.endswith(suf) and len(tok) > len(suf) + 1:
                    base = tok[:-len(suf)]
                    if base in self.by_head:
                        add([base, suf], ["deriv"], base, "派生")
                    elif base in self.verb_stems:
                        add([base, suf], ["deriv"], base + "mbi", "派生")
        # 同一个词头既整词查到、又切开查到（gidambi / gida-mbi，tucike / tuci-ke）：只留切开的，词尾信息多
        split_heads = {x[2] for x in found if len(x[0]) > 1}
        found = [x for x in found if len(x[0]) > 1 or x[2] not in split_heads]
        rank = {"词头": 0, "变形": 0, "动词": 1, "名词": 2, "复数": 2, "派生": 3}
        found.sort(key=lambda x: (rank[x[3]], len(x[0])))
        return tuple((tuple(p), tuple(k), h, w) for p, k, h, w in found[:MAX_CANDS])

    def laodang(self, mnc):
        """例句和乾隆本（《满文老档》）有连续 6 个词一样（小差别抹平后比）。"""
        if not self.manroto:
            return False
        if not hasattr(self, "_mr_grams"):
            sk = [skel(w) for w, _ in self.manroto]
            self._mr_grams = {tuple(sk[i:i + 6]) for i in range(len(sk) - 5)}
        return bool(grams6(WORD.findall(norm(mnc))) & self._mr_grams)

    def variants(self, tok, edits):
        """按小差别换着拼，最多换 edits 个字母。"""
        out, frontier = set(), {tok}
        for _ in range(edits):
            nxt = set()
            for w in frontier:
                for i, c in enumerate(w):
                    for a in ALT.get(c, ""):
                        nxt.add(w[:i] + a + w[i + 1:])
            out |= nxt
            frontier = nxt
        out.discard(tok)
        return sorted(out)

    def align(self, toks):
        """在乾隆本里找这一页，逐词对上：{页里第几个词: 乾隆本那个词}。对不上返回 {}。"""
        if not self.manroto or len(toks) < 8:
            return {}, None
        if not hasattr(self, "_inv"):
            self._inv = defaultdict(list)
            for p, (w, _) in enumerate(self.manroto):
                self._inv[w].append(p)
        votes = Counter()
        for i, w in enumerate(toks):
            ps = self._inv.get(w, [])
            if 0 < len(ps) <= 50:  # 只拿少见的词投票
                for p in ps:
                    votes[(p - i) // 40] += 1
        if not votes:
            return {}, None
        (b, n), = votes.most_common(1)
        if n < max(3, len(toks) // 10):
            return {}, None
        lo = max(0, b * 40 - 40)
        win = self.manroto[lo:lo + len(toks) + 120]
        sm = difflib.SequenceMatcher(None, toks, [w for w, _ in win], autojunk=False)
        mapping = {}
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "replace" and i2 - i1 == j2 - j1:
                for k in range(i2 - i1):
                    mapping[i1 + k] = win[j1 + k][0]
        blocks = [m for m in sm.get_matching_blocks() if m.size]
        span = (win[blocks[0].b][1], win[blocks[-1].b + blocks[-1].size - 1][1]) if blocks else None
        return mapping, span

    @staticmethod
    def old_forms(tok):
        """老写法换成新写法：每条规则单换一次，再全换一次。"""
        out, allw = [], tok
        for pat, rep in OLD_SPELL:
            w = pat.sub(rep, tok)
            if w != tok and w not in out:
                out.append(w)
            allw = pat.sub(rep, allw)
        if allw != tok and allw not in out:
            out.append(allw)
        return out

    def old_cands(self, tok, have):
        out = []
        for v in self.old_forms(tok):
            for p, k, h, w in self.analyze(v):
                key = ("-".join(p), h)
                if key not in have and len(out) < OLD_MAX:
                    have.add(key)
                    out.append(dict(split=key[0], kinds=list(k), head=h, how=f"老写法作 {v}"))
        return out

    def lookup(self, toks):
        """整页：每个词的候选切法；查不到的借乾隆本、换小差别再查。"""
        qmap, span = self.align(toks)
        out = []
        for i, t in enumerate(toks):
            cands = [dict(split="-".join(p), kinds=list(k), head=h, how=w) for p, k, h, w in self.analyze(t)]
            # 整词就是词头的（amba）不再试老写法，免得 amba 出个 an-ba
            old = [] if any(c["how"] in ("词头", "变形") for c in cands) else self.old_cands(
                t, {(c["split"], c["head"]) for c in cands})
            if old:
                cands = cands[:MAX_CANDS - len(old)] + old
            if not cands and i in qmap and qmap[i] != t:
                cands = [dict(split="-".join(p), kinds=list(k), head=h, how=f"乾隆本作 {qmap[i]}")
                         for p, k, h, w in self.analyze(qmap[i])]
            if not cands:
                for edits in (1, 2):
                    for v in self.variants(t, edits):
                        cands += [dict(split="-".join(p), kinds=list(k), head=h, how=f"换拼作 {v}")
                                  for p, k, h, w in self.analyze(v)]
                    if cands:
                        break
                cands = cands[:MAX_CANDS]
            out.append({"i": i, "tok": t, "cands": cands, "oov": not cands})
        return out, span

    def find_phrases(self, toks, items):
        """多词词组（副词条）：前面几个词一样，最后一个词能还原成词组的末词。"""
        out = []
        for i, t in enumerate(toks):
            for ws, e in self.phrases.get(t, []):
                j = i + len(ws)
                if j <= len(toks) and toks[i:j - 1] == ws[:-1]:
                    last = items[j - 1]
                    if toks[j - 1] == ws[-1] or any(c["head"] == ws[-1] for c in last["cands"]):
                        out.append({"span": [i, j - 1], "head": e["head"], "entry": e["id"]})
        return out


# ---------- 义项、例句 ----------

def sense_id(e, n):
    return f"{e['head']}{'^' + str(e['homonym']) if e.get('homonym') else ''}#{n}"


def definition(s):
    t = s["text"]
    for x in s["examples"]:
        a = t.find(x["mnc_raw"])
        b = t.find(x["zh"], a) if a >= 0 and x["zh"] else -1
        if a >= 0:
            t = t[:a] + (t[b + len(x["zh"]):] if b >= 0 else "")
    t = re.sub(r"\s+", " ", to_mollendorff(t)).strip(" ：:")
    return t[:200] + ("……" if len(t) > 200 else "")


def senses_of(e, skip, fixed):
    ss = [s for s in e["senses"] if s["n"]] or e["senses"][:1]
    out = []
    for s in ss:
        exs = [x for x in s["examples"] if not skip(x)]
        exs.sort(key=lambda x: (SRC_RANK.get(x["src_no"], 9), len(x["mnc"])))
        sid = sense_id(e, s["n"] or 1)
        out.append({"id": sid, "def": definition(s), "fixed": fixed.get(sid),
                    "examples": [{"mnc": x["mnc"], "zh": x["zh"], "src": x["src"]} for x in exs[:EX_PER_SENSE]]})
    out.sort(key=lambda s: s["fixed"] is None)
    return out


def morphemes(ix, toks):
    out = []
    for t in toks:
        a = ix.analyze(t)
        if a:
            parts = a[0][0]
            out += [parts[0]] + ["-" + p for p in parts[1:]]
        else:
            out.append(t)
    return out


class BM25:
    def __init__(self, docs, k1=1.5, b=0.75):
        self.k1, self.b, self.n = k1, b, len(docs)
        self.len = [len(d) for d in docs]
        self.avg = sum(self.len) / max(1, self.n)
        self.tf = [Counter(d) for d in docs]
        self.inv = defaultdict(list)
        for i, d in enumerate(self.tf):
            for t in d:
                self.inv[t].append(i)
        self.idf = {t: math.log(1 + (self.n - len(v) + 0.5) / (len(v) + 0.5)) for t, v in self.inv.items()}

    def top(self, q, k, skip=()):
        sc = defaultdict(float)
        for t in set(q):
            for d in self.inv.get(t, []):
                f = self.tf[d][t]
                sc[d] += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[d] / self.avg))
        return [(d, s) for d, s in sorted(sc.items(), key=lambda x: -x[1]) if d not in skip][:k]


def example_pool(ix, no_man, extra=()):
    pool = [{"mnc": x["mnc"], "zh": x["zh"], "src": x["src"], "src_no": x["src_no"]}
            for e in ix.entries for s in e["senses"] for x in s["examples"]]
    for f in extra:
        pool += [json.loads(ln) for ln in Path(f).read_text(encoding="utf-8").splitlines() if ln.strip()]
    pool = [p for p in pool if not (no_man and p.get("src_no") == 2)
            and not (p.get("src_no") == 48 and ix.laodang(p["mnc"]))]
    seen, uniq = set(), []
    for p in pool:
        if p["mnc"] not in seen:
            seen.add(p["mnc"])
            uniq.append(p)
    return uniq, BM25([morphemes(ix, WORD.findall(norm(p["mnc"]))) for p in uniq])


def sentences(raw_toks):
    """按标点断句；太短的并到前一句，太长的每 20 个词切一段。"""
    sents, cur = [], []
    for t, end in raw_toks:
        cur.append(t)
        if end:
            sents.append(cur)
            cur = []
    if cur:
        sents.append(cur)
    merged = []
    for s in sents:
        if merged and len(s) < 5:
            merged[-1] += s
        else:
            merged.append(s)
    out = []
    for s in merged:
        out += [s[k:k + 20] for k in range(0, len(s), 20)]
    return out


# ---------- 读一页转写 ----------

def read_page(text):
    """拉丁转写 → [(词, 后面是不是句末)]。占位符里有字的取字（[INSERT: x]、[DEL: x]），没字的跳过。"""
    text = re.sub(r"\[(?:insert|del2?|paste):\s*([^\]]*)\]", r" \1 ", norm(text))
    text = re.sub(r"\[[a-z0-9]+\]", " ", text)
    out = []
    for m in re.finditer(r"([a-zūšž']+)|([.,;:!?。，；：/|])", text):
        if m.group(1):
            out.append([m.group(1), False])
        elif out:
            out[-1][1] = True
    return [tuple(x) for x in out]


# ---------- 出卡 ----------

def make_card(ix, name, text, no_man=False, pool=None):
    raw = read_page(text)
    toks = [t for t, _ in raw]
    items, span = ix.lookup(toks)
    phrases = ix.find_phrases(toks, items)
    fixed = json.loads(LEXICON.read_text(encoding="utf-8")) if LEXICON.exists() else {}
    by_id = {e["id"]: e for e in ix.entries}
    heads, sufs = [], []
    for it in items:
        for c in it["cands"]:
            if c["head"] not in heads:
                heads.append(c["head"])
            for p, k in zip(c["split"].split("-")[1:], c["kinds"]):
                if (p, k) not in sufs:
                    sufs.append((p, k))
        if it["tok"] in ix.suf_desc and (it["tok"], "noun") not in sufs:  # 单独写的格助词 i、de、be、ci
            sufs.append((it["tok"], "noun"))
    # 和本页某句是同一句的例句不放（小差别抹平后连续 6 个词一样）：免得把现成译文送进卡里照抄
    page_grams = grams6(toks)

    def skip(x):
        return ((no_man and x.get("src_no") == 2) or (x.get("src_no") == 48 and ix.laodang(x["mnc"]))
                or bool(grams6(WORD.findall(norm(x["mnc"]))) & page_grams))
    entries = []
    for h in heads:
        for e in ix.by_head.get(h, []):
            entries.append(e)
            ref = re.match(r"^同\s*([a-zšžū' ]+?)[。.]?$", definition(e["senses"][0])) if e["senses"] else None
            if ref and ref.group(1) not in heads:
                heads.append(ref.group(1))
    entries += [by_id[p["entry"]] for p in phrases]
    words = []
    for e in entries:
        if any(w["entry"] == e["id"] for w in words):
            continue
        words.append({"entry": e["id"], "head": e["head"], "homonym": e.get("homonym"), "pos": e.get("pos"),
                      "senses": senses_of(e, skip, fixed)})
    suffixes, seen = [], set()
    for f, k in sufs:
        for s in ix.suf_desc.get(f, []):
            if s["kind"] == k and s["id"] not in seen:
                seen.add(s["id"])
                suffixes.append({"id": s["id"], "desc": s["desc"][:90] + ("……" if len(s["desc"]) > 90 else "")})
    examples = []
    if pool:
        plist, bm = pool
        used, taken = set(), set()
        for k, s in enumerate(sentences(raw)):
            got = 0
            for d, sc in bm.top(morphemes(ix, s), EX_PER_SENT * 4, used):
                if got == EX_PER_SENT:
                    break
                used.add(d)
                g = grams6(WORD.findall(norm(plist[d]["mnc"])))
                if skip(plist[d]) or g & taken:  # 词典在几个词条下引了同一句、只差几个字的，只留一条
                    continue
                taken |= g
                got += 1
                examples.append({"sent": k, "score": round(sc, 2), **{x: plist[d][x] for x in ("mnc", "zh", "src")}})
        examples = sorted(examples, key=lambda x: -x["score"])[:EX_PER_PAGE]
        examples.sort(key=lambda x: x["sent"])
    card = {"page": name, "tokens": items, "phrases": phrases, "words": words, "suffixes": suffixes,
            "examples": examples, "manroto_span": span, "oov": sorted({it["tok"] for it in items if it["oov"]}),
            "no_man": no_man}
    return card


def render(card):
    L = [f"# 查词卡：{card['page']}", "",
         "逐词那一层每个词选一种切法和一个义项编号。都不合适就写\"词典外\"并说理由。", "", "## 逐词", ""]
    first = {}
    for it in card["tokens"]:
        first.setdefault(it["tok"], []).append(it["i"])
    shown = set()
    for it in card["tokens"]:
        t = it["tok"]
        if t in shown:
            continue
        shown.add(t)
        pos = "、".join(str(i + 1) for i in first[t])
        cs = "；".join(f"{c['split']}（{c['head']}" + ("" if c["how"] in ("词头", "动词", "名词", "变形") else f"，{c['how']}") + "）"
                      for c in it["cands"]) or "词典外"
        L.append(f"* {t}〔第 {pos} 词〕：{cs}")
    if card["phrases"]:
        L += ["", "## 词组", ""]
        L += [f"* 第 {p['span'][0] + 1}–{p['span'][1] + 1} 词：{p['head']}" for p in card["phrases"]]
    L += ["", "## 词条", ""]
    for w in card["words"]:
        L.append(f"### {w['head']}{'^' + str(w['homonym']) if w['homonym'] else ''}" + (f" [{w['pos']}]" if w["pos"] else ""))
        for s in w["senses"]:
            L.append(f"* `{s['id']}`" + ("（已定）" if s["fixed"] else "") + f" {s['def']}")
            L += [f"  * 例：{x['mnc']} ／ {x['zh']}《{x['src']}》" for x in s["examples"]]
        L.append("")
    if card["suffixes"]:
        L += ["## 词尾", ""] + [f"* `{s['id']}` {s['desc']}" for s in card["suffixes"]] + [""]
    if card["examples"]:
        L += ["## 相似例句", ""] + [f"* {x['mnc']} ／ {x['zh']}《{x['src']}》" for x in card["examples"]] + [""]
    return "\n".join(L)


def load_manroto():
    toks = []
    for ln in MANROTO.read_text(encoding="latin-1").splitlines():
        m = re.match(r"^f?(\d{9})\s?(.*)", ln)
        if not m:
            continue
        body = re.sub(r"\d+/\d+|---|#", " ", m[2]).replace('U"', "ū").replace('S"', "š").replace('Z"', "ž")
        toks += [(w, m[1]) for w in WORD.findall(norm(body))]
    return toks


def build_index():
    entries = [json.loads(ln) for ln in (XMH / "entries.jsonl").read_text(encoding="utf-8").splitlines()]
    return Index(entries, load_suffixes(), load_manroto() if MANROTO.exists() else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--no-man", action="store_true")
    ap.add_argument("--pool", action="append", default=[])
    ap.add_argument("--out", default=str(ROOT / "05_translation" / "cards"))
    a = ap.parse_args()
    ix = build_index()
    pool = example_pool(ix, a.no_man, a.pool)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for f in a.files:
        name = Path(f).stem
        card = make_card(ix, name, Path(f).read_text(encoding="utf-8"), a.no_man, pool)
        (out / f"{name}.json").write_text(json.dumps(card, ensure_ascii=False, indent=1), encoding="utf-8")
        md = render(card)
        (out / f"{name}.md").write_text(md, encoding="utf-8")
        n = len(card["tokens"])
        print(f"{name}: {n} 词，查到 {n - sum(t['oov'] for t in card['tokens'])}，词典外 {len(card['oov'])} 种，"
              f"词条 {len(card['words'])}，相似例句 {len(card['examples'])}，卡 {len(md)} 字，乾隆本 {card['manroto_span']}")


if __name__ == "__main__":
    main()
