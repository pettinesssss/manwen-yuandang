"""照乾隆本改识别稿：哪些信、哪些改、哪些不用。"""
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import book_grade as G  # noqa: E402
import ql_fix as F  # noqa: E402

FORMS = {"ofi": Counter(obi=9), "waha": Counter(waha=5), "waka": Counter(waka=5), "julergi": Counter(julegi=3), "amban": Counter(amban=4)}
VOCAB = Counter("obi waha waka julegi amban amba hong de".split())


def d(h, q, op, **k):
    return F.decide(h, q, op, FORMS, VOCAB, **k)


def test_spelling_follows_yuandang_not_qianlong():
    assert d("obi", "ofi", "minor") == ("ok", "obi")       # 原档就这么写，不换成 ofi
    assert d("julgi", "julergi", "spell") == ("fix", "julegi")
    assert d("waka", "waha", "minor") == ("fix", "waha")   # 没圈点时图上一样，读音照乾隆本
    assert d("sefu", "sebu", "minor") == ("mask", "sefu")  # 没学过原档怎么写，不换


def test_rewritten_words_are_not_used():
    assert d("amba", "amban", "sub", flank=True)[0] == "mask"
    assert d("hong", "waha", "sub", flank=True)[0] == "mask"
    assert d("xxxxxx", "amban", "sub")[0] == "mask"
    assert d("xxxxxx", "amban", "sub", flank=True) == ("fix", "amban")


def test_fix_page_only_touches_fixed_words():
    t = "[DEL: waka de] obi, waka. [INSERT: hong] [UNCLEAR] julgi"
    seq = [x for x in G.ocr_tokens(t) if x["kind"] in ("word", "unc")]
    ops = [("same", [0], ["ofi"]), ("minor", [1], ["waha"]), ("g_only", [2], []), ("unc_skip", [3], []), ("spell", [4], ["julergi"])]
    new, dec = F.fix_page(t, (seq, ops, "B"), FORMS, VOCAB)
    assert new == "[DEL: waka de] obi, waha. [INSERT: hong] [UNCLEAR] julegi"
    assert [(i, c) for i, c, *_ in dec] == [(0, "ok"), (1, "fix"), (2, "mask"), (4, "fix")]
    new, dec = F.fix_page(t, (seq, [], "C"), FORMS, VOCAB)  # 找不到位置的页一个词都不用
    assert new == t and {x[1] for x in dec} == {"mask"}


def test_pair():
    assert F.pair("emu juwe ilan".split(), "emu ilan".split()) == [0, None, 1]
