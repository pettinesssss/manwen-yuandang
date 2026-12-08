"""翻译底稿核对（tr_src_check.py）和底稿订正（tr_run.apply_fixes）。"""
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import tr_run as R  # noqa: E402
import tr_src_check as S  # noqa: E402

VOC = Counter(dict.fromkeys("dahaha gurun i manggi hoton tereci tafabi geli cooha siyun waha".split(), 9))


def tk(s):
    return S.toks([(w, n) for n, w in enumerate(s.split())])


def seg(a, b):
    segs, same = S.segments(tk(a), tk(b))
    return [([tk(a)[i]["w"] for i in x], [tk(b)[j]["w"] for j in y], p) for x, y, p in segs], len(same)


def test_tokens_drop_doubt_marks_and_keep_place():
    a = tk("jul〔?c〕 (geren) uweribi*, (註一) han")
    assert [(t["w"], t["kind"], t["at"]) for t in a] == [("julc", "word", 0), ("geren", "del", 1), ("uweribi", "word", 2), ("han", "word", 4)]


def test_segments_join_neighbouring_differences():
    got, same = seg("han be dahulu ukanju be gaiha", "han be dahaha gurun i ukanju be gaiha")
    assert got == [(["dahulu"], ["dahaha", "gurun", "i"], 1)] and same == 5
    got, _ = seg("singgebume goloi niyalma", "singgebume gaiha manggi goloi niyalma")
    assert got == [([], ["gaiha", "manggi"], 0)]


def test_judge():
    j = lambda a, b, e="", pw=(): S.judge(a.split(), b.split(), e.split() or [""] * len(b.split()), VOC, set(pw))[0]  # noqa: E731
    assert j("tatabi", "tafabi", "tafabi") == "底稿错"
    assert j("dele", "deie", "dele") == "裁定稿错"
    assert j("", "gaiha manggi", "gaiha manggi") == "底稿错"          # 底稿漏了，原档图上有
    assert j("", "gaiha manggi") == "裁定稿错"                        # 裁定稿多出来的，原档图上没有
    assert j("sabi geren nikan", "", pw=("sabi", "nikan")) == "裁定稿错"
    assert j("te reci", "tereci") == "底稿错"                         # 断开了
    assert j("gurun geli", "gurungeli") == "裁定稿错"                 # 粘住了
    assert j("jugun", "jugūn") == "写法"
    assert j("abc", "xyz") == "没法定"


def test_misprint_needs_every_condition():
    ev = lambda w, t="A", why="": {"w": w, "tier": t, "why": why}  # noqa: E731
    m = lambda w, e, n=1, near=(): S.misprint(w, e, VOC, Counter({w: n}), set(near))  # noqa: E731
    assert m("sjyun", ev("siyun"))
    assert not m("sjyun", ev("siyun"), n=2)            # 书上不止一处，不像排错
    assert not m("sjyun", ev("siyun", "B"))            # 乾隆本不撑腰
    assert not m("sjyun", ev("siyun", why="照乾隆本改，原认 x"))
    assert not m("hotoni", ev("hoton"))                # 多个词尾，是乾隆本改的
    assert not m("sjyun", ev("siyun"), near=("siyun",))  # 对齐错了一格
    assert not m("cooha", ev("waha"))                  # 别的册里有这个词


def test_read_right():
    assert S.read_right("buce-kini", "bucekini", [])
    assert S.read_right("šun", "siyun", [{"split": "šun"}])
    assert not S.read_right("hebe", "hehebe", [{"split": "hehe-be"}])
    assert not S.read_right("", "siyun", [])


def page():
    w = lambda x, p="": {"m": x, "z": "", "p": p}  # noqa: E731
    return {"key": "v1_p035", "lines": [[w("han"), {"leaf": "1a/1b"}, w("dahulu")], [w("gū"), {"mark": "○"}, w("sin", ","), w("waha", ".")]]}


def words(p):
    return [x.get("m", x.get("leaf", x.get("mark"))) for ln in p["lines"] for x in ln]


def test_apply_fixes_keeps_leaves_and_marks():
    fx = [{"at": 1, "n": 1, "new": ["dahaha", "gurun"]}, {"at": 2, "n": 2, "new": ["gūsin,"]}, {"at": 4, "n": 0, "new": ["manggi"]}]
    assert words(R.apply_fixes(page(), fx)) == ["han", "1a/1b", "dahaha", "gurun", "gūsin,", "○", "manggi", "waha"]
    assert words(R.apply_fixes(page(), [{"at": 5, "n": 0, "new": ["manggi"]}]))[-1] == "manggi"
    assert words(R.apply_fixes(page(), [])) == words(page())


def test_half_words_stored_as_marks_are_replaced_too():
    p = {"key": "x", "lines": [[{"mark": "(註一)"}, {"mark": "t〔?e〕"}, {"m": "isu", "z": "", "p": ""}, {"m": "han", "z": "", "p": ""}]]}
    a = S.g3_tokens(p)
    assert [(t["w"], t["at"]) for t in a] == [("te", 0), ("isu", 1), ("han", 2)]
    assert words(R.apply_fixes(p, [{"at": 0, "n": 2, "new": ["teisu"]}])) == ["(註一)", "teisu", "han"]


def test_apply_moves_old_files_once(tmp_path):
    for sub, name in (("out", "v1_p035.json"), ("cards", "v1_p035.json"), ("cards", "v1_p035.md"), ("input", "v1_p035.txt"), ("out", "v1_p036.json"), ("before_recheck", "v1_p035.json"), ("../recheck", "v1_p035.json")):
        f = tmp_path / "huang" / sub / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(sub, encoding="utf-8")
    dst = tmp_path / "text_fixes.json"
    S.apply({"v1_p035": [{"at": 0, "n": 1, "new": ["han"]}]}, tmp_path, dst)
    d = tmp_path / "huang"
    assert not (d / "out/v1_p035.json").exists() and (d / "before_redo_src/out/v1_p035.json").exists()
    assert (d / "before_redo_src/recheck/v1_p035.json").exists() and not (d / "before_recheck/v1_p035.json").exists()
    assert (d / "before_redo_src/cards/v1_p035.md").exists() and (d / "out/v1_p036.json").exists()
    assert list(json.loads(dst.read_text(encoding="utf-8"))) == ["v1_p035"]
    with pytest.raises(SystemExit):
        S.apply({}, tmp_path, dst)
