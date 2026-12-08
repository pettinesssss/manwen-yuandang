"""第 3 天：MANROTO 归一和查找、广禄本一面拆词、逐词加权对齐、分级。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ql_align as A  # noqa: E402
import ql_index as Q  # noqa: E402

HAVE_DATA = (ROOT / "00_raw_sources" / "MANROTO.txt").exists() and A.PAIRS.exists()


def test_manroto_line_normalize():
    words, marks, paren = Q.parse_line('# HU"RHAN HIYA, S"UN 1/2 TUMEN --- CILCIN* ( ERE GEMU; ) G\'AI;')
    assert [w for w, _ in words] == ["hūrhan", "hiya", "šun", "tumen", Q.GAP, "cilcin", "ere", "gemu", "g'ai"]
    assert marks == [("#", 0), ("1/2", 3)]
    why = dict(words)
    assert "带 *" in why["cilcin"] and "括号" in why["ere"] and "括号" in why["gemu"] and why["g'ai"] == ""
    assert paren is False


def test_manroto_continuation_lines_join(tmp_path):
    f = tmp_path / "m.txt"
    f.write_text('f101000101 TONGKI FUKA;\n101000102 COOHA BE\nGU"WALIYAKA\n101000103 TERE\n', encoding="latin-1")
    lines = Q.read_lines(f)
    assert [(x[0], x[4]) for x in lines] == [("101000101", "TONGKI FUKA;"), ("101000102", 'COOHA BE GU"WALIYAKA'),
                                              ("101000103", "TERE")]
    assert Q.fmt_loc(101, 1, 2) == "太祖朝第1卷 第1页第2行"
    assert Q.fmt_loc(239, 531, 2).startswith("太宗天聪朝第39卷")


def test_face_tokens_brackets_insert_star():
    words = [("emu", 1, 1), ("(註一)", 1, 1), ("(aika", 1, 1), ("bade)", 1, 2), ("[INSERT: juwe ilan]", 1, 2),
             ("uwesihun*", 1, 2), ("(止)", 1, 3), ("……", 1, 3), ("gisun.", 1, 3)]
    t = A.face_tokens(words)
    assert [(x["w"], x["kind"]) for x in t] == [("emu", "word"), ("aika", "del"), ("bade", "del"), ("juwe", "word"),
                                                ("ilan", "word"), ("uwesihun", "word"), (A.UNC, "unc"), (A.UNC, "unc"),
                                                ("gisun", "word")]
    assert [x["ins"] for x in t[3:5]] == [True, True] and t[5]["star"] and t[1]["ln"] == 1 and t[2]["ln"] == 2


def test_face_tokens_deletion_from_previous_face():
    """一面开头的闭括号：前面的字是从上一面涂过来的，也算涂掉。"""
    t = A.face_tokens([("tere", 1, 1), ("bira)", 1, 1), ("dooha", 1, 1)])
    assert [x["kind"] for x in t] == ["del", "del", "word"]


def test_label_clean():
    assert A.label_clean("a [DEL: b [DEL2: c] d] e [INSERT: f g] [UNCLEAR] h, [DEL] i.") == ["a", "e", "f", "g", "h", "i"]


def test_weights():
    assert A.word_cost("tere", "tere") == (0.0, "same")
    assert A.word_cost("jusen", "jušen") == (A.W_MINOR, "minor")
    assert A.word_cost("bodo", "putu") == (A.W_MINOR, "minor")  # b/p、o/u、d/t 都是小差别
    assert A.word_cost("gaibi", "gaifi") == (A.W_MINOR, "minor")  # b/f 第 3 天加进小差别
    assert A.word_cost("gaibi", "gaime") == (A.W_FULL, "sub")
    # 老满文写法（制作人定算小差别）
    for g, q in [("uile", "weile"), ("uwesihun", "wesihun"), ("siyun", "šun"), ("bosiome", "bošome"),
                 ("siusiha", "šusiha"), ("gisumbe", "gisunbe")]:
        assert A.word_cost(g, q) == (A.W_MINOR, "minor"), (g, q)
    assert A.word_cost("sini", "šini")[1] == "minor"  # s/š 本来就是小差别
    assert A.word_cost("uile", "baita")[1] == "sub"
    cost, ops = A.align(["gisumbe", "alaha"], ["gisun", "be", "alaha"])
    assert [op for op, _, _ in ops if op not in A.SILENT] == ["split"]


def test_align_ops():
    g = "ere cooha ulai gurun de gaime jusen genehe".split()
    q = "tere inenggi ere cooha ula i gurun de gaifi jušen amba genehe sere".split()
    cost, ops = A.align(g, q)
    kinds = [op for op, _, _ in ops if op not in A.SILENT]
    assert kinds == ["split", "sub", "minor", "q_only"]
    assert cost == pytest.approx(A.W_MINOR * 2 + A.W_FULL * 2)


def test_align_gap_and_unclear_not_scored():
    g = ["ere", "cooha", A.UNC, "gurun", "de", "morin", "ihan", "genehe"]
    q = ["ere", "cooha", "ula", "i", "gurun", "de", Q.GAP, "genehe"]
    cost, ops = A.align(g, q)
    assert cost == 0.0
    assert [op for op, _, _ in ops if op not in A.SILENT] == ["unc_absorb", "unc_absorb", "gap_absorb", "gap_absorb"]


def test_gap_does_not_swallow_a_real_match():
    """缺文处吞字要有代价：能对上的字不许整段塞进缺文里。"""
    g = "cooha be gaifi alin i dade ilihai tutaha".split()
    q = [Q.GAP] + "cooha be gaifi alin i dade ilihai tutaha".split()
    cost, ops = A.align(g, q)
    assert cost == 0.0 and not any(op == "gap_absorb" for op, _, _ in ops)


def test_grade():
    assert A.grade(0.95, 50, False) == "A"
    assert A.grade(0.60, 50, False) == "B"
    assert A.grade(0.30, 50, True) == "B"  # 位置找得准，只是改得多
    assert A.grade(0.30, 50, False) == "C"
    assert A.grade(1.0, 3, True) == "C"  # 太短


@pytest.mark.skipif(not HAVE_DATA, reason="本机没有底本")
def test_real_search_and_faces():
    ql = Q.Qianlong()
    best = ql.candidates("cooha be waki seme tumen cooha be unggibi tosoho tere tosoho cooha be acaha".split(), 3)[0]
    assert ql.where(best[1])[0] == "101000102"
    faces = A.load_faces()
    # 拆出来的词和 pairs.csv 的标签去掉占位符以后一致（标签里漏进叶码的那一面除外）
    bad = [f["side"] for f in faces if not A.re.search(r"\d", f["label"])
           and [t["w"] for t in f["toks"] if t["kind"] == "word"] != A.label_clean(f["label"])]
    assert bad == []
    f3a = next(f for f in faces if f["vol"] == 1 and f["side"] == "3a")
    res = A.compare_face(f3a, ql)
    first_q = next(qj[0] for op, _, qj in res["best"]["ops"] if qj and op != "q_edge")
    assert ql.where(first_q)[0].startswith("1010001") and res["best"]["sim"] >= A.A_SIM


def test_spell_vs_change():
    """替换里分开"同一个词的两种写法"和"改了词"（2026-12-01 加）。用自造的小词典。"""
    import tr_card as tc
    ent = lambda h, d="": {"id": h, "head": h, "homonym": None, "forms": [], "pos": "", "kind": "M",  # noqa: E731
                           "senses": [{"n": 0, "text": d, "examples": []}] if d else []}
    sufs = [{"forms": ["i", "ni"], "no": 0, "desc": "名词领格附加成分", "kind": "noun", "id": "-i/-ni"},
            {"forms": ["rakū"], "no": 0, "desc": "动词否定", "kind": "end", "id": "-rakū"},
            {"forms": ["hakū", "hokū"], "no": 0, "desc": "动词否定过去", "kind": "end", "id": "-hakū"},
            {"forms": ["ha", "he", "ho"], "no": 1, "desc": "动词过去", "kind": "end", "id": "-ha(1)"},
            {"forms": ["me"], "no": 0, "desc": "动词并列", "kind": "end", "id": "-me"},
            {"forms": ["bu"], "no": 0, "desc": "动词使动-被动态", "kind": "mid", "id": "-bu"}]
    heads = ["amba", "amban", "julergi", "umiyesun", "miyoocan", "jase", "i", "ni", "suwayan", "sohon"]
    ix = tc.Index([ent(h) for h in heads] + [ent(h) for h in ("donjimbi", "tucimbi", "ombi", "wambi", "burulambi", "ere")]
                  + [ent("burlambi", "同 burulambi。"), ent("babi", "〈旧〉"), ent("baibi"), ent("tere")], sufs)
    A.set_lexicon(ix)
    try:
        same = [("miocan", "miyoocan"), ("mo", "moo"), ("uttala", "utala"), ("julegi", "julergi"), ("imisun", "umiyesun"),
                ("ohokū", "ohakū"), ("i", "ni"), ("guwangnin i", "guwangning ni"), ("enggederi", "enggeder"),
                ("burlame", "burulame"), ("wasimbubi", "wasibufi"), ("jasei", "jase"), ("ulai", "ula"), ("babi", "baibi")]
        changed = [("amba", "amban"), ("donjirakū", "tucirakū"), ("suwayan", "sohon"), ("hong taiji", "duici beile"),
                   ("wabuha", "waha"), ("esen", "ere"), ("tere", "ere")]
        assert [p for p in same if not A.spell_eq(*p)] == []
        assert [p for p in changed if A.spell_eq(*p)] == []
    finally:
        A.set_lexicon(None)
        A._LEX["tried"] = False


def test_join_runs():
    """连着的一段改动拼起来比：只是连写分写加拼法的并成一条写法差别；真改了的不动。"""
    class QL:
        toks = [(w, "", "") for w in "emdubei ba bade salibuhakū duici beile".split()]
    words = "emu dubei baba de salibuha akū hong taiji".split()
    ops = [("sub", [0], [0]), ("g_only", [1], []), ("sub", [2], [1]), ("sub", [3], [2]),
           ("same", [4], [3]), ("g_only", [5], []), ("sub", [6], [4]), ("sub", [7], [5])]
    out, cost = A.join_runs(ops, 7.0, words, QL)
    assert out[0] == ("spell", [0, 1, 2, 3], [0, 1, 2])   # emu dubei baba de = emdubei ba bade，一整段并成一条
    assert out[1][0] == "same"
    assert [o[0] for o in out[2:]] == ["g_only", "sub", "sub"]  # akū hong taiji → duici beile 拼起来对不上，是改动
    assert abs(cost - (7.0 - 4 + A.W_MINOR)) < 1e-9
