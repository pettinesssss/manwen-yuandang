"""照乾隆本造的训练数据：哪些词算数、位置对不对、验证集和留着的页没混进去。"""
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "02_train")]

import book_grade as G  # noqa: E402
import ql_train as T  # noqa: E402
from span_mask import token_mask  # noqa: E402

DS = ROOT / "01_data_prep/datasets"
FORMS = {"julergi": Counter(julegi=3)}
VOCAB = Counter("obi waka julegi amban hong de".split())


def cmp_of(text, ops):
    return [t for t in G.ocr_tokens(text) if t["kind"] in ("word", "unc")], ops, "B"


def picked(label, spans):
    return [label[a:b] for a, b in spans]


def test_spans_follow_fixed_words():
    t = "[DEL: waka] obi, julgi amban. de"
    ops = [("same", [0], ["obi"]), ("spell", [1], ["julergi"]), ("same", [2], ["amban"]), ("same", [3], ["de"])]
    label, spans, use, _ = T.make(t, cmp_of(t, ops), FORMS, VOCAB)
    assert label == "[DEL: waka] obi, julegi amban. de"
    assert picked(label, spans) == ["obi", "julegi", "amban", "de", ""]  # 最后一段是"写完了"
    assert use == {0, 1, 2, 3}


def test_words_after_a_gap_and_lonely_words_are_not_taught():
    t = "obi amban de hong waka obi de"
    ops = [("same", [0], ["obi"]), ("same", [1], ["amban"]), ("q_only", [], ["xx"]), ("same", [2], ["de"]),
           ("sub", [3], ["zzzzzz"]), ("same", [4], ["waka"]), ("g_only", [5], []), ("g_only", [6], [])]
    label, spans, use, _ = T.make(t, cmp_of(t, ops), FORMS, VOCAB)
    assert use == {0, 1}
    assert picked(label, spans) == ["obi", "amban"]  # 页末的词不算数，就不教"写完了"


def test_token_mask():
    s = "obi, julegi<|im_end|>"
    off = [(0, 3), (3, 4), (4, 8), (8, 11), (11, 21)]
    assert token_mask(s, off, [(0, 3), (5, 11)]) == [True, False, True, True, False]
    assert token_mask(s, off, [(5, 11), (11, 21)]) == [False, False, True, True, True]
    assert token_mask("a b", [(0, 3)], [(0, 1), (2, 3)]) == [False]


@pytest.mark.skipif(not (DS / "ql_train.jsonl").exists(), reason="本机数据不在")
def test_built_data():
    def load(n):
        return [json.loads(x) for x in (DS / n).read_text(encoding="utf-8").splitlines()]

    def pages(rs):
        return {r["page_1969"] for r in rs}
    new, hold, val, train = (load(n) for n in ("ql_train.jsonl", "ql_hold.jsonl", "val.jsonl", "train.jsonl"))
    assert len(pages(new)) == len(new) > 2000
    assert not pages(new) & (pages(hold) | pages(val) | pages(train)) and not pages(hold) & (pages(val) | pages(train))
    assert not {r["leaf"] for r in new + hold} & set(T.GOLD_CE)
    banned = set().union(*(T.grams(r["label"]) for r in val))
    for r in new:
        assert (ROOT / r["image"]).exists() and not T.grams(r["label"]) & banned
        n = len(r["label"])
        ends = [s for s in r["spans"] if s[0] == n]
        ws = [s for s in r["spans"] if s[0] < n]
        assert len(ws) >= T.MIN_WORDS and all(a < b <= n for a, b in ws) and len(ends) <= 1
        assert all(b <= c for (_, b), (c, _) in zip(ws, ws[1:]))
        assert all(not any(ch in "[]., \n" for ch in r["label"][a:b]) for a, b in ws)


def test_load_final_reverts_minor_and_skips_unread(tmp_path):
    """读定稿当底稿：只差圈点、照乾隆本换过的词换回原认，别的改动照留；没认出来的页当写到上限。"""
    text = "šerin weilembio bodome"
    rows = [{"page": 5, "ce": "張字", "unread": False, "text": text,
             "spans": [[0, 5, "A", "只差圈点，照乾隆本定，原认 serin"], [6, 15, "A", "照乾隆本改，原认 uilerakū"], [16, 22, "U", "第三轮 bodoro"]]},
            {"page": 6, "ce": "張字", "unread": True, "text": "x", "spans": []}]
    (tmp_path / "03_張字.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    res = T.load_final(tmp_path)
    assert res[5]["text"] == "serin weilembio bodome" and res[5]["finish"] == "stop"
    assert res[6]["finish"] == "length"
