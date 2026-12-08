"""满译汉自动检查（translation_flow.md 5.2）。

用法：python scripts/tr_check.py <查词卡.json> <译文.json>...
  译文.json：模型交回的一页，格式见 translation_flow.md 第 6 节。
  逐词那层每条的 sense 写卡里的义项编号或词尾编号；用"词典外"时要带 why 写理由。
输出：05_translation/checks/<译文名>.check.json 和 .md；屏幕上打一行"过/不过"。
自测：python scripts/tr_check.py --dummy <查词卡.json> <假译文.json>，从卡里机械拼一份假译文（不是翻译）。
"""
import difflib
import functools
import json
import re
import sys
from pathlib import Path

import opencc

ROOT = Path(__file__).resolve().parent.parent
GLOSSARY = ROOT / "05_translation" / "glossary"
OUT = ROOT / "05_translation" / "checks"
S2T, T2S = opencc.OpenCC("s2t"), opencc.OpenCC("t2s")
ALIAS = json.loads((GLOSSARY / "names_alias.json").read_text(encoding="utf-8")) if (GLOSSARY / "names_alias.json").exists() else {}
# 只当简体用的字：OpenCC 字表里它对应的正体写法不包括它自己（杀→殺 算；占→佔/占、后→後/后 不算）
_ST = Path(opencc.__file__).parent / "dictionary" / "STCharacters.txt"
# 再去掉台湾正体也照用的字（群/羣、峰/峯：字表只列了旧字形，2026-11-30 翻《荒字》时误报，Claude 定）
S2TW = opencc.OpenCC("s2tw")
SIMPLIFIED = {c for c, _, v in (ln.partition("\t") for ln in _ST.read_text(encoding="utf-8").splitlines())
              if len(c) == 1 and c not in v.split() and S2TW.convert(c) != c}

NUMBERS = set("emu juwe ilan duin sunja ninggun nadan jakūn uyun juwan tofohon orin gūsin dehi susai ninju "
              "nadanju jakūnju uyunju tanggū minggan tumen".split())
NUM_CHARS = set("一二三四五六七八九十百千萬万兩两廿卅零〇0123456789")
COLORS = set("niowanggiyan niohon fulgiyan fulahūn suwayan sohon šanyan šahūn sahaliyan sahahūn".split())
ANIMALS = set("singgeri ihan tasha gūlmahūn muduri meihe morin honin bonio coko indahūn ulgiyan".split())
WENYAN = set("之乎者也矣焉乃")
WENYAN_MAX = 3.0  # 每百字超过几个算文言腔太密（Claude 定，考试时定线）


def heads_of(it):
    return {c["head"] for c in it["cands"]}


def sense_head(sid):
    return re.split(r"[\^#]", sid)[0]


def mentioned(z, baihua):
    """汉义或专名在白话里出现了没有。模型常写成「黃（戊）」「淑勒汗（聰明汗）」：括号里外、顿号分开的几种写法有一种出现就算（Claude 定）。"""
    bh = S2T.convert(baihua)
    parts = [x for x in re.split(r"[（）()、/，,；;：:\s]+", S2T.convert(z)) if x]
    raw = [x for x in re.split(r"[（）()、/，,；;：:\s]+", z) if x]  # OpenCC 按词转：「游擊」单转成「遊擊」、在「代子游擊」里不转，原样也比一次（2026-12-08 Claude 加）
    return any(x in bh for x in parts) or any(x in baihua for x in raw) if parts else True


def norm_sense(sid):
    """模型写法不一的义项编号认成一样：「詞典外」=「词典外」，「词尾-i」=「-i」，去掉反引号（Claude 定，2026-11-30 考试时加）。"""
    s = str(sid or "").strip().strip("`").strip()
    if T2S.convert(s) == "词典外":
        return "词典外"
    return re.sub(r"^(词尾|詞尾)\s*[:：]?\s*", "", s)


def redline_rule(glossary):
    """把红线词表"至少要有"那块写成交代里的一条（2026-12-01 加：Hydrogen 只看泛泛的规矩时常写成明朝、珠申、宰了）。
    表改了交代跟着变，规则只在表里写一处。"""
    items = []
    for head, need in glossary["must"].items():
        if head.startswith("_"):
            continue
        if head.endswith("mbi"):
            name = f"{head}（{head[:-3]}- 的各种形式都算）"
        elif "š" in head:
            name = f"{head}（老写法 {head.replace('š', 's')} 也算）"
        else:
            name = head
        items.append(f"{name}：{'、'.join(need)}" + ("" if len(need) == 1 else "（至少用其中一个）"))
    return "下面几个词，逐词那层的汉义（zh）里必须有这里的字，不换成别的说法：" + "；".join(items) + "。"


def check(card, tr, glossary=None, names=None):
    glossary = glossary or {"must": {}, "ban": {}}
    names = names or {}
    toks = card["tokens"]
    gloss = [dict(g, sense=norm_sense(g.get("sense"))) if isinstance(g, dict) else {} for g in tr.get("gloss", [])]
    tr = {**tr, "gloss": gloss}
    baihua = tr.get("baihua", "")
    probs = []  # (类别, 是否算不过, 说明)

    # 1 漏译：逐词那层的词数、顺序和转写一模一样
    a, b = [t["tok"] for t in toks], [g.get("tok", "") for g in gloss]

    def at(i1, i2):
        return f"第 {i1 + 1} 词" if i2 - i1 == 1 else f"第 {i1 + 1}–{i2} 词"
    if a != b:
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if op == "delete":
                probs.append(("漏译", True, f"{at(i1, i2)}没译：{' '.join(a[i1:i2])}"))
            elif op == "insert":
                probs.append(("漏译", True, f"多出了原文没有的词：{' '.join(b[j1:j2])}"))
            elif op == "replace":
                probs.append(("漏译", True, f"{at(i1, i2)}对不上：原文 {' '.join(a[i1:i2])}，译文写 {' '.join(b[j1:j2])}"))
    pairs = [(toks[i], gloss[j]) for i, j in _aligned(a, b)]
    for t, g in pairs:
        if not str(g.get("zh", "")).strip():
            probs.append(("漏译", True, f"第 {t['i'] + 1} 词 {t['tok']} 没写汉义"))

    # 2 义项编号必须在卡里，而且是这个词的
    senses = {s["id"]: w["head"] for w in card["words"] for s in w["senses"]}
    suf_ids = {s["id"] for s in card["suffixes"]}
    phrase_heads = {}
    for p in card["phrases"]:
        for k in range(p["span"][0], p["span"][1] + 1):
            phrase_heads.setdefault(k, set()).add(p["head"])
    for t, g in pairs:
        sid = g.get("sense", "")
        if sid == "词典外":
            if not str(g.get("why", "")).strip():
                probs.append(("义项", True, f"第 {t['i'] + 1} 词 {t['tok']} 写了词典外，没写理由"))
            continue
        if sid in suf_ids:
            continue
        if sid not in senses:
            probs.append(("义项", True, f"第 {t['i'] + 1} 词 {t['tok']} 的义项 {sid or '（空）'} 卡里没有"))
        elif senses[sid] not in heads_of(t) | phrase_heads.get(t["i"], set()):
            probs.append(("义项", False, f"第 {t['i'] + 1} 词 {t['tok']} 选的 {sid} 不在这个词的候选里（多半是卡没认出老满文写法，只提醒）"))

    # 3 数目、干支、人名地名：白话里都要出现
    def chosen(t, g):  # 选的义项属于这个词才算数；选错的已经在第 2 条报过
        h = sense_head(g.get("sense", "")) if g.get("sense") in senses else None
        return h if h in heads_of(t) | phrase_heads.get(t["i"], set()) else None
    for k, (t, g) in enumerate(pairs):
        h = chosen(t, g)
        if h in NUMBERS or t["tok"] in NUMBERS or any(c["split"].split("-")[0] in NUMBERS for c in t["cands"]):
            miss = [c for c in str(g.get("zh", "")) if c in NUM_CHARS and c not in S2T.convert(baihua) + T2S.convert(baihua)]
            if miss:
                probs.append(("数目", True, f"第 {t['i'] + 1} 词 {t['tok']}（{g.get('zh')}）白话里没有：{''.join(miss)}"))
        if t["tok"] in COLORS and k + 1 < len(pairs) and pairs[k + 1][0]["tok"] in ANIMALS:
            for tt, gg in (pairs[k], pairs[k + 1]):
                z = str(gg.get("zh", "")).strip()
                if z and not mentioned(z, baihua):
                    probs.append(("干支", True, f"第 {tt['i'] + 1} 词 {tt['tok']}（{z}）白话里没有"))
    for n in tr.get("names", []):
        z = str(n.get("zh", "")).strip()
        if z and not mentioned(z, baihua):
            probs.append(("专名", True, f"报上来的{n.get('type', '专名')}「{z}」白话里没有"))
    name_zh = {n.get("i"): str(n.get("zh", "")) for n in tr.get("names", [])}
    for t, _ in pairs:  # 专名表（5.6）：照表写（只查这页译文在 names 里报了的词号，拿 names 报的 zh 比）
        if t["i"] in name_zh and t["tok"] in names:
            want = names[t["tok"]]
            got = name_zh[t["i"]]
            if S2T.convert(got) in {S2T.convert(w) for w in ALIAS.get(t["tok"], [])}:
                continue  # 制作人定"留"的写法（names_alias.json），那种场合也对（2026-12-07）
            if S2T.convert(got) != S2T.convert(want):
                probs.append(("专名", True, f"第 {t['i'] + 1} 词 {t['tok']} 专名表写「{want}」，译文报的是「{got}」"))
            if S2T.convert(want) not in S2T.convert(baihua) and want not in baihua:
                probs.append(("专名", True, f"专名「{want}」白话里没有"))

    # 4 红线词：强制直译底线 + 白话里的美化词反查原句
    for t, g in pairs:
        h = chosen(t, g)
        if h in glossary["must"] and not h.startswith("_"):
            z = S2T.convert(str(g.get("zh", "")))
            if not any(w in z for w in glossary["must"][h]):
                probs.append(("红线", True, f"第 {t['i'] + 1} 词 {t['tok']} 译成「{g.get('zh')}」，至少要有："
                                           f"{'、'.join(glossary['must'][h])}"))
    bh = S2T.convert(baihua)
    skip = glossary["ban"].get("_不算", {})
    for word, allow in glossary["ban"].items():
        if word.startswith("_") or word not in functools.reduce(lambda s, w: s.replace(w, ""), skip.get(word, []), bh):
            continue
        if not any(tk["tok"].startswith(s) or any(c["split"].startswith(s) for c in tk["cands"]) for s in allow for tk in toks):
            probs.append(("红线", True, f"白话里有「{word}」，原文里找不到对应的词"))

    # 5 简体字：白话、逐词汉义、注释里有只当简体用的字（用 OpenCC 的字表认）
    texts = [("白话", baihua)] + [(f"第 {t['i'] + 1} 词汉义", str(g.get("zh", ""))) for t, g in pairs] + \
            [("注释", json.dumps(tr.get("notes", []), ensure_ascii=False))]
    for where, s in texts:
        bad = sorted({c for c in s if c in SIMPLIFIED})
        if bad:
            probs.append(("简体字", True, f"{where}里有简体字：{'、'.join(bad)}"))

    # 6 文言腔：只标出来，不算不过
    n = sum(baihua.count(c) for c in WENYAN)
    dens = 100 * n / max(1, len(baihua))
    if dens > WENYAN_MAX:
        probs.append(("文言腔", False, f"「之乎者也矣焉乃」每百字 {dens:.1f} 个，超过 {WENYAN_MAX}"))
    return {"page": card["page"], "pass": not any(f for _, f, _ in probs),
            "problems": [{"type": c, "fail": f, "msg": m} for c, f, m in probs], "wenyan_per100": round(dens, 1)}


def _aligned(a, b):
    out = []
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        out += [(blk.a + k, blk.b + k) for k in range(blk.size)]
    return out


def render(rep, name):
    L = [f"# 检查报告：{name}", "", f"**{'过' if rep['pass'] else '不过'}**（文言字每百字 {rep['wenyan_per100']} 个）", ""]
    if not rep["problems"]:
        L.append("没有问题。")
    for p in rep["problems"]:
        L.append(f"* {'【不过】' if p['fail'] else '【提醒】'}{p['type']}：{p['msg']}")
    return "\n".join(L) + "\n"


def dummy(card):
    """从卡里机械拼一份假译文：每个词取第一种切法的第一个义项、释义头一个词。只给检查脚本自测用，不是翻译。"""
    first = {}
    for w in card["words"]:
        for s in w["senses"]:
            first.setdefault(w["head"], s)
    gloss = []
    for t in card["tokens"]:
        s = next((first[c["head"]] for c in t["cands"] if c["head"] in first), None)
        zh = S2T.convert(re.split(r"[，,；;：:。（(、 ]", s["def"].lstrip("〈〉官植禽兽宗公"))[0]) if s else "某"
        gloss.append({"i": t["i"], "tok": t["tok"], "split": t["cands"][0]["split"] if t["cands"] else t["tok"],
                      "sense": s["id"] if s else "词典外", "zh": zh or "某", "gram": "",
                      **({} if s else {"why": "假译文：卡里没有"})})
    return {"page": card["page"], "gloss": gloss, "baihua": "".join(g["zh"] for g in gloss) + "。",
            "notes": [], "translit_doubts": [], "names": []}


def load_json(p, default):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    if sys.argv[1] == "--dummy":  # python scripts/tr_check.py --dummy 卡.json 假译文.json
        card = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        Path(sys.argv[3]).write_text(json.dumps(dummy(card), ensure_ascii=False, indent=1), encoding="utf-8")
        return print("假译文写到", sys.argv[3])
    card = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    glossary = load_json(GLOSSARY / "gloss_glossary.json", {"must": {}, "ban": {}})
    names = load_json(GLOSSARY / "names.json", {})
    OUT.mkdir(parents=True, exist_ok=True)
    for f in sys.argv[2:]:
        name = Path(f).stem
        rep = check(card, json.loads(Path(f).read_text(encoding="utf-8")), glossary, names)
        (OUT / f"{name}.check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        (OUT / f"{name}.check.md").write_text(render(rep, name), encoding="utf-8")
        fails = sum(p["fail"] for p in rep["problems"])
        print(f"{name}: {'过' if rep['pass'] else '不过'}，不过 {fails} 处，提醒 {len(rep['problems']) - fails} 处")


if __name__ == "__main__":
    main()
