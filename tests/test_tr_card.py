"""查词卡脚本的测试。用自造的小词表，不读词典（词典在版权期，不进 git）；汉字一律用占位字。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tr_card as tc  # noqa: E402


def ex(mnc, src_no=1, zh="甲乙。"):
    return {"mnc_raw": mnc, "mnc": mnc, "zh": zh, "src": f"{src_no}·某", "src_no": src_no}


def ent(i, head, pos="名", senses=None, forms=(), hom=None, kind="M"):
    senses = senses or [{"n": 0, "text": "释义甲。", "examples": []}]
    return {"id": i, "head": head, "homonym": hom, "forms": list(forms), "pos": pos, "kind": kind, "senses": senses}


SUFS = [
    {"forms": ["ha", "he", "ho"], "no": 1, "desc": "动词陈述式过去时附加成分：例。", "kind": "end"},
    {"forms": ["fi"], "no": 0, "desc": "动词随后副动形式附加成分：例。", "kind": "end"},
    {"forms": ["me"], "no": 0, "desc": "动词并列副动形式附加成分：例。", "kind": "end"},
    {"forms": ["bu"], "no": 0, "desc": "动词使动-被动态附加成分：例。", "kind": "mid"},
    {"forms": ["i", "ni"], "no": 0, "desc": "名词领格附加成分：例。", "kind": "noun"},
    {"forms": ["de"], "no": 0, "desc": "名词与格附加成分：例。", "kind": "noun"},
    {"forms": ["be"], "no": 2, "desc": "名词宾格附加成分：例。", "kind": "noun"},
    {"forms": ["se"], "no": 0, "desc": "名词的复数附加成分：例。", "kind": "noun"},
]
for s in SUFS:
    s["id"] = "-" + "/-".join(s["forms"]) + (f"({s['no']})" if s["no"] else "")

ENTRIES = [
    ent(0, "genembi", "不及", [{"n": 1, "text": "去：甲乙。 cooha genehe.《1·实》兵去了。",
                               "examples": [ex("cooha genehe.", 1, "兵去了。")]}]),
    ent(1, "abka", senses=[{"n": 1, "text": "天。", "examples": []}, {"n": 2, "text": "天气。", "examples": []}]),
    ent(2, "ja"), ent(3, "jase"),
    ent(4, "tucimbi", "不及"),
    ent(5, "jimbi", "不及", forms=["jidere"]),
    ent(6, "unggimbi", "及"),
    ent(7, "cooha", senses=[{"n": 1, "text": "兵：甲乙。 manju cooha alin de genehe.《2·满》丙。 cooha tucike.《48·档》丁。",
                             "examples": [ex("manju cooha alin de genehe.", 2), ex("cooha tucike.", 48)]}]),
    ent(8, "jase jafambi", "", kind="S"),
    ent(9, "jafambi", "及"),
    ent(10, "alin"),
]


def make_ix(manroto=None):
    return tc.Index(ENTRIES, SUFS, manroto)


def splits(ix, tok):
    return [("-".join(p), h) for p, k, h, w in ix.analyze(tok)]


def test_analyze():
    ix = make_ix()
    assert splits(ix, "genehe")[0] == ("gene-he", "genembi")
    assert splits(ix, "abkai")[0] == ("abka-i", "abka")
    assert splits(ix, "jase") == [("jase", "jase")]          # 整词是词头，不再拆成 ja-se
    assert ("gene-he-de", "genembi") in splits(ix, "genehede")  # 动词形式再带格
    assert ("tuci-bu-fi", "tucimbi") in splits(ix, "tucibufi")  # 动词中缀
    assert ("jidere", "jimbi") in splits(ix, "jidere")          # 不规则形式
    kinds = {"-".join(p): k for p, k, h, w in ix.analyze("genehede")}
    assert kinds["gene-he-de"] == ("end", "noun")


def test_old_spelling_and_manroto():
    ix = make_ix()
    it, _ = ix.lookup(["ungkifi"])
    assert any(c["head"] == "unggimbi" and c["how"].startswith("换拼作") for c in it[0]["cands"])
    page = "cooha alin de genehe manggi abka ungkifi tucike jase jafafi".split()
    mr = [(w, "100000001") for w in "tere cooha alin de genehe manggi abka unggifi tucike jase jafafi".split()]
    ix = make_ix(mr)
    mapping, span = ix.align(page)
    assert mapping.get(6) == "unggifi" and span
    items, _ = ix.lookup(page)
    assert items[6]["cands"][0]["how"] == "乾隆本作 unggifi"


def test_old_manchu_forms():
    """《荒字》里查词卡没认出的五种老写法（2026-12-01 补）。"""
    es = ENTRIES + [ent(20 + i, h) for i, h in enumerate(
        ["hecen", "gisun", "jui", "weile", "šun", "wesihun", "ba", "bade", "hafan", "amba", "an"])] + [
        ent(40, "ilimbi", "不及"), ent(41, "bošombi", "及")]
    ix = tc.Index(es, SUFS + [{"forms": ["sa"], "no": 0, "desc": "名词的复数附加成分：例。", "kind": "noun", "id": "-sa"}])
    items, _ = ix.lookup("hecembe gisumbe juse hafasa uile uwesihun siun siyun bosiome genebi ilibi bade amba genembi".split())
    got = {it["tok"]: [(c["split"], c["head"]) for c in it["cands"]] for it in items}
    assert ("hecen-be", "hecen") in got["hecembe"] and ("gisun-be", "gisun") in got["gisumbe"]  # b 前 m = n
    assert ("jui-se", "jui") in got["juse"] and ("hafan-sa", "hafan") in got["hafasa"]          # 复数前丢 i、n
    assert got["uile"] == [("weile", "weile")] and got["uwesihun"] == [("wesihun", "wesihun")]  # ui = wei
    assert got["siun"] == got["siyun"] == [("šun", "šun")]                                      # si(y) + 元音 = š
    assert ("bošo-me", "bošombi") in got["bosiome"]
    assert ("gene-fi", "genembi") in got["genebi"] and ("ili-fi", "ilimbi") in got["ilibi"]     # -bi = -fi
    assert got["bade"] == [("bade", "bade"), ("ba-de", "ba")]                                   # 词头照留，也拆 ba-de
    assert got["amba"] == [("amba", "amba")]           # 整词是词头的不试老写法（不出 an-ba）
    assert all(not c["how"].startswith("老写法") for c in items[-1]["cands"])  # -mbi 不当 -bi 换
    assert items[0]["cands"][0]["how"] == "老写法作 hecenbe"


def test_card_filters_and_render():
    ix = make_ix([(w, "100000001") for w in "x cooha tucike y z w v u".split()])
    pool = tc.example_pool(ix, no_man=True)
    srcs = {p["src_no"] for p in pool[0]}
    assert 2 not in srcs                    # --no-man 不用《2·满》
    page = "manju cooha genehe. jase jafafi, abkai de [UNCLEAR] [INSERT: alin] genehe."
    card = tc.make_card(ix, "t", page, no_man=True, pool=pool)
    assert all(x["src"] != "2·某" for w in card["words"] for s in w["senses"] for x in s["examples"])
    assert [p["head"] for p in card["phrases"]] == ["jase jafambi"]
    assert "alin" in [t["tok"] for t in card["tokens"]]    # [INSERT: x] 取里面的字，[UNCLEAR] 跳过
    assert {s["id"] for s in card["suffixes"]} >= {"-ha/-he/-ho(1)", "-i/-ni", "-de"}
    md = tc.render(card)
    assert "## 逐词" in md and "`genembi#1`" in md and "jase jafambi" in md


def test_same_sentence_filter():
    e = ent(0, "genembi", "不及", [{"n": 1, "text": "去。",
                                   "examples": [ex("tere cooha alin de genehe manggi amasi jihe."),
                                                ex("cooha genehe.")]}])
    ix = tc.Index([e], SUFS)
    card = tc.make_card(ix, "t", "tere coogha alin te genehe manggi amasi jihe.")  # 老满文拼法，小差别抹平后同一句
    assert [x["mnc"] for x in card["words"][0]["senses"][0]["examples"]] == ["cooha genehe."]


def test_laodang_48():
    ix = make_ix([(w, "100000001") for w in "a b c d e f g".split()])
    assert ix.laodang("a b c d e f.")
    assert not ix.laodang("a b c x e f.")


def test_read_page():
    assert tc.read_page("Han hendume, [DEL: ere] [UNCLEAR] tere.") == [("han", False), ("hendume", True), ("ere", False), ("tere", True)]
