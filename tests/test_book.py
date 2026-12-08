"""段三：认全书（断点续认、到点停）、识别稿拆词、分级。"""
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import book_grade as G  # noqa: E402
import book_idle as I  # noqa: E402
import book_ocr as B  # noqa: E402
import ql_align as A  # noqa: E402

ROWS = [{"page_1969": str(p), "vol": str(v), "ce": c, "file": "x.png", "blank": "0"}
        for p, v, c in [(1, 1, "荒字"), (2, 1, "荒字"), (3, 1, "荒字"), (4, 2, "張字"), (5, 2, "張字")]]


@pytest.fixture(autouse=True)
def fake_images(tmp_path, monkeypatch):
    (tmp_path / "01_data_prep").mkdir()
    (tmp_path / "01_data_prep/x.png").write_bytes(b"png")
    monkeypatch.setattr(B, "ROOT", tmp_path)


def ok(png):
    return "emu juwe", "stop", 0, {"total_output_tokens": 3}


def test_run_resumes_and_survives_half_line(tmp_path):
    out = tmp_path / "o"
    assert B.run("m", out, ROWS[:2], "p", ask=ok) == (2, "")
    with open(out / "v01.jsonl", "ab") as f:  # 写到一半断了
        f.write('{"page": 3, "text": "e'.encode())
    assert sorted(B.load_results(out)) == [1, 2]
    assert B.run("m", out, ROWS, "p", workers=2, ask=ok) == (3, "")
    res = B.load_results(out)
    assert sorted(res) == [1, 2, 3, 4, 5] and res[4]["ce"] == "張字" and (out / "v02.jsonl").exists()
    assert B.run("m", out, ROWS, "p", ask=ok) == (0, "")


def test_run_stops_after_errors_and_outside_hours(tmp_path):
    def bad(png):
        raise OSError("断了")
    n, why = B.run("m", tmp_path / "a", ROWS, "p", ask=bad)
    assert n == 0 and "5 页出错" in why and not B.load_results(tmp_path / "a")
    h = time.localtime().tm_hour
    assert B.run("m", tmp_path / "b", ROWS, "p", hours=(h + 1, h + 1), ask=ok) == (0, "到钟点了")


def test_run_yields_after_a_page(tmp_path):
    q = iter([False, False, True])
    assert B.run("m", tmp_path / "y", ROWS, "p", ask=ok, waiting=lambda: next(q)) == (2, "让显卡")
    assert len(B.load_results(tmp_path / "y")) == 2


def idle_world(busy_at, codes, left=10, hours_ok=lambda t: True):
    """假的时钟和显卡：busy_at(t) 说那时忙不忙，每趟认 3 页。"""
    w = {"t": 0, "left": left, "runs": [], "codes": iter(codes)}

    def run_once():
        w["runs"].append(w["t"])
        r = next(w["codes"])
        w["left"] -= 3 if r in (0, 5, 6) else 0
        w["t"] += 30
        return r
    w["code"] = I.loop(run_once, lambda: max(0, w["left"]), (8, 22), busy=lambda: busy_at(w["t"]), clock=lambda: w["t"],
                       sleep=lambda s: w.update(t=w["t"] + s), in_hours=lambda h: hours_ok(w["t"]), say=lambda s: None)
    return w


def test_idle_waits_until_quiet_then_runs_to_end():
    w = idle_world(lambda t: "忙" if t < 100 else "", [6, 6, 6, 0])
    assert w["code"] == 0 and len(w["runs"]) == 4 and w["runs"][0] >= 100 + I.QUIET - 5
    assert all(b - a >= 30 + I.REST_QUIET for a, b in zip(w["runs"], w["runs"][1:]))


def test_idle_leaves_short_gaps_alone_after_yielding():
    """别人连着跑、中间只空 40 秒：让过一次以后，15 分钟内不再钻这种空当。"""
    w = idle_world(lambda t: "忙" if t % 300 < 260 else "", [6, 6, 6, 6])
    assert all(b - a >= I.REST for a, b in zip(w["runs"], w["runs"][1:]))


def test_idle_never_runs_while_busy_or_out_of_hours():
    w = idle_world(lambda t: "忙" if t % 200 < 120 else "", [6, 6, 6, 6])
    assert all(t % 200 >= 120 for t in w["runs"])
    w = idle_world(lambda t: "", [5, 6, 6, 6], hours_ok=lambda t: t > 5000)
    assert min(w["runs"]) > 5000


def test_idle_stops_after_three_errors_but_not_for_memory():
    assert idle_world(lambda t: "", [1, 1, 1])["code"] == 1
    assert idle_world(lambda t: "", [4, 4, 4, 4, 1, 6, 1, 6, 1, 6, 6])["code"] == 0


def test_hours():
    at = lambda h: time.struct_time((2026, 12, 2, h, 59, 0, 0, 0, 0))  # noqa: E731
    assert [B.in_hours((8, 22), at(h)) for h in (7, 8, 21, 22)] == [False, True, True, False]


def test_pick():
    assert [r["page_1969"] for r in B.pick(ROWS, vol=2)] == ["4", "5"]
    assert [r["page_1969"] for r in B.pick(ROWS, sample=1)] == ["2", "5"]
    assert [r["page_1969"] for r in B.pick(ROWS, pages={3, 4})] == ["3", "4"]


def test_ocr_tokens():
    t = G.ocr_tokens("○ emu [DEL: juwe. [INSERT: ilan] duin] sunja,ninggun [INSERT: nadan] [UNCLEAR] [DEL] jakūn [DEL: uyun")
    assert [(x["w"], x["kind"]) for x in t] == [
        ("emu", "word"), ("juwe", "del"), ("ilan", "del"), ("duin", "del"), ("sunja", "word"), ("ninggun", "word"),
        ("nadan", "word"), (A.UNC, "unc"), ("jakūn", "word"), ("uyun", "del")]
    assert [x["w"] for x in t if x["ins"]] == ["ilan", "nadan"]
    assert {x["grp"] for x in t if x["kind"] == "del"} == {1, 2}
    assert [x["w"] for x in G.ocr_tokens("emu] juwe")] == ["emu", "juwe"]


def test_ocr_tokens_same_words_as_labels():
    s = "a [DEL: b [DEL2: c] d] e [INSERT: f g] [UNCLEAR] h, [DEL] i."
    assert [x["w"] for x in G.ocr_tokens(s) if x["kind"] == "word"] == A.label_clean(s)


def test_looping():
    assert G.looping("a b c d e".split() * 4) and not G.looping("a b c d e".split() * 3)


@pytest.mark.skipif(not (ROOT / "00_raw_sources/MANROTO.txt").exists(), reason="没有乾隆本")
def test_grade_page_on_qianlong_text():
    ql = A.Qianlong()
    words = [w for w, _, _ in ql.toks[5000:5090] if w != "[GAP]"]
    rec = {"page": 9, "vol": 1, "ce": "荒字", "text": " ".join(words), "finish": "stop"}
    row, d = G.grade_page(rec, ql)
    assert row["分级"] == "A" and row["改动词数"] == 0 and d["q"] and "<i" not in d["g"]
    words[10:40] = ["xxxx"] * 30
    row, d = G.grade_page({**rec, "text": " ".join(words), "finish": "length"}, ql)
    assert row["分级"] == "B" and "陷进重复" in row["说明"] and 'class="f"' in d["g"]
    row, _ = G.grade_page({**rec, "text": "qqq www xxx " * 20}, ql)
    assert row["分级"] == "C"


def test_reports(tmp_path):
    row, d = {"1969页": 9, "册": 1, "原档": "荒字", "分级": "A", "相似度": "0.950", "说明": ""}, {"g": "a", "q": "b", "t": "</script>"}
    tot = G.write_reports(tmp_path, [(row, d, "x.png")], {"荒字": 2})
    assert tot["A"] == 1 and "ce_01.html" in (tmp_path / "index.html").read_text(encoding="utf-8")
    page = (tmp_path / "ce_01.html").read_text(encoding="utf-8")
    assert page.count("</script>") == 1 and "第 " in page


def test_book_score_counts_missing_pages_as_all_wrong():
    import book_score as S
    gold = [{"page_1969": 1, "leaf": "荒字1", "label": "emu juwe"}, {"page_1969": 2, "leaf": "昃字1", "label": "ilan"}]
    out = S.summarize(gold, {1: {"text": "emu juwe"}})
    assert out["荒字"]["dist"] == 0 and out["昃字"]["dist"] == 4 and out["合计"]["missing"] == 1 and out["合计"]["chars"] == 12


def test_two_machines_share_one_folder(tmp_path):
    seen = []

    def her(png):
        if not seen:  # 她认头一页的时候，本机把剩下的都认了
            B.run("m", tmp_path, ROWS[:-1], "p", ask=ok)
        seen.append(1)
        return ok(png)

    assert B.run("m@4080", tmp_path, ROWS, "p", ask=her, tag="_her") == (1, "")
    res = B.load_results(tmp_path)
    assert len(res) == len(ROWS) and res[int(ROWS[-1]["page_1969"])]["model"] == "m@4080"
    assert list(tmp_path.glob("*_her.jsonl"))


def test_ask_her_returns_same_shape():
    import val_lms
    got = val_lms.ask_her("p", b"x", 9, ask=lambda *a: ("abka", "stop", {"predicted_n": 3}))
    assert got[:3] == ("abka", "stop", 0) and got[3]["total_output_tokens"] == 3


def test_moves_counts_both_passes():
    row = lambda g, bad="": {"分级": g, "说明": bad}
    old = {1: row("B"), 2: row("C", "像是陷进重复，这页认坏了"), 3: row("A"), 4: row("C")}
    new = {1: row("A"), 2: row("B"), 3: row("B"), 5: row("A")}
    n, (a, b), bad, mv = G.moves(old, new, {1, 2, 3, 4, 5})
    assert n == 3 and (a["A"], a["B"], a["C"]) == (1, 1, 1) and (b["A"], b["B"], b["C"]) == (1, 2, 0)
    assert bad == [1, 0] and mv == {"BA": 1, "CB": 1, "AB": 1}


def test_cut_off_copy_never_replaces_a_finished_one(tmp_path):
    ln = '{"page": %d, "text": "%s", "finish": "%s"}' + chr(10)
    (tmp_path / "v08.jsonl").write_text(ln % (1, "good", "stop") + ln % (2, "bad", "length"), encoding="utf-8")
    (tmp_path / "v08_her.jsonl").write_text(ln % (1, "bad", "length") + ln % (2, "good", "stop"), encoding="utf-8")
    assert {p: r["text"] for p, r in B.load_results(tmp_path).items()} == {1: "good", 2: "good"}
