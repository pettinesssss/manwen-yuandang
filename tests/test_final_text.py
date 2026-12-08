"""定稿转写：可信档、照乾隆本改、补涂改。词流用假的比对结果，不读乾隆本。"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import book_grade as G  # noqa: E402
import final_text as T  # noqa: E402

VOCAB = Counter("tere inenggi amba cooha genehe morin beile".split())
FORMS = {w: Counter({w: 5}) for w in VOCAB}


def cmp_of(text, ops):
    """ops：[(操作, 词流下标, 乾隆本的词)]"""
    return [t for t in G.ocr_tokens(text) if t["kind"] != "del"], ops, "B" if ops else "C"


def tiers(res):
    return {res[0][a:b]: t for a, b, t, _ in res[1]}


def same(text):
    return [("same", [i], [w]) for i, w in enumerate(text.split())]


def test_agree_with_qianlong_is_A():
    t = "tere inenggi amba"
    out, spans = T.finalize(t, "tere inenggi xxxx", cmp_of(t, same(t)), FORMS, VOCAB)
    assert out == t and [s[2] for s in spans] == ["A", "A", "A"]


def test_differs_from_qianlong():
    t = "tere morin amba"
    ops = [("same", [0], ["tere"]), ("sub", [1], ["cooha"]), ("same", [2], ["amba"])]
    assert tiers(T.finalize(t, t, cmp_of(t, ops), FORMS, VOCAB))["morin"] == "B"  # 两轮一样
    assert tiers(T.finalize(t, "tere beile amba", cmp_of(t, ops), FORMS, VOCAB))["morin"] == "U"  # 两轮不一样
    out, spans = T.finalize(t, "tere cooha amba", cmp_of(t, ops), FORMS, VOCAB)  # 第三轮和乾隆本合
    assert out == "tere cooha amba" and spans[1][2] == "A" and "morin" in spans[1][3]


def test_page_not_in_qianlong():
    t = "tere morin amba"
    assert tiers(T.finalize(t, "tere morin beile", cmp_of(t, []), FORMS, VOCAB)) == {"tere": "C", "morin": "C", "amba": "U"}


def test_deletion_only_in_other_draft():
    t = "tere inenggi amba cooha"
    out, spans = T.finalize(t, "tere [DEL: inenggi] amba cooha", cmp_of(t, same(t)), FORMS, VOCAB)
    assert out == "tere [DEL: inenggi] amba cooha" and tiers((out, spans))["inenggi"] == "U"
    out, spans = T.finalize(t, "tere inenggi [DEL: morin beile] amba cooha", cmp_of(t, same(t)), FORMS, VOCAB)
    assert out == "tere inenggi [DEL: morin beile] amba cooha" and tiers((out, spans))["morin beile"] == "U"


def test_missing_word_needs_both_witnesses():
    t = "tere inenggi cooha genehe"
    ops = same(t)
    ops.insert(2, ("q_only", [], ["amba"]))
    out, spans = T.finalize(t, "tere inenggi amba cooha genehe", cmp_of(t, ops), FORMS, VOCAB)
    assert out == "tere inenggi amba cooha genehe" and tiers((out, spans))["amba"] == "A"
    assert T.finalize(t, t, cmp_of(t, ops), FORMS, VOCAB)[0] == t  # 只有乾隆本有，不补


def test_gold_volume():
    t = "tere inenggi amba"
    res = T.finalize(t, t, cmp_of(t, same(t)), FORMS, VOCAB, "tere inenggi, beile")
    assert res[0] == t and tiers(res) == {"tere": "S", "inenggi": "S", "amba": "U"}


def test_spans_cover_words_and_text_kept():
    t = "○ tere, [DEL: morin] inenggi. [UNCLEAR] amba"
    out, spans = T.finalize(t, t, cmp_of(t, []), FORMS, VOCAB)
    assert out == t and [out[a:b] for a, b, *_ in spans] == ["tere", "morin", "inenggi", "amba"]
