"""第 2 天：广禄本识别打分、比对回写、占位符、叶码切面、页码换算。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import guanglu_gold as gg  # noqa: E402
import ocr_compare as oc  # noqa: E402
import ocr_score as osc  # noqa: E402


def test_score_counts_diacritics_and_symbols():
    r = osc.score(osc.norm("hūlame 20b/21a (amba beile) gisun*"), osc.norm("hulame 20b/21a (amba beile) gisun*"))
    assert r["dist"] == 1
    assert r["dia"] == (0, 1)
    assert r["sym"] == (3, 3)
    assert r["leaf"] == (1, 1)


def test_compare_diff_and_apply_roundtrip(tmp_path):
    a, b, out = tmp_path / "a", tmp_path / "b", tmp_path / "o"
    a.mkdir(), b.mkdir()
    (a / "1_001.txt").write_text("ama han i banjaha jili\nniggūn gucube\n", encoding="utf-8")
    (b / "1_001.txt").write_text("ama han i banjiha jili\nninggun gucube\n", encoding="utf-8")
    d = tmp_path / "d.jsonl"
    oc.main_diff(a, b, d)
    import json
    ds = [json.loads(l) for l in open(d, encoding="utf-8")]
    assert [(x["main"], x["ref"], x["line"]) for x in ds] == [("banjaha", "banjiha", 1), ("niggūn", "ninggun", 2)]
    r = tmp_path / "r.jsonl"
    r.write_text("".join(json.dumps({"id": x["id"], "reading": x["ref"]}, ensure_ascii=False) + "\n" for x in ds), encoding="utf-8")
    oc.main_apply(a, d, r, out)
    assert (out / "1_001.txt").read_text(encoding="utf-8") == "ama han i banjiha jili\nninggun gucube\n"


def test_label_placeholders():
    lab, stars, notes = gg.to_label("○ ……(註一) cooha (aika bade) 【ere】 (……) uwesihun* (......) gisun.".split())
    assert lab == "○ [UNCLEAR] cooha [DEL: aika bade] [DEL2: ere] [DEL] uwesihun [DEL] gisun."
    assert stars == ["uwesihun*"]
    assert notes == ["(註一)"]


def test_label_han_marker_unclear():
    # 括号里的汉字记号（止、訂等）换成 [UNCLEAR]；注号照旧去掉，括号里的满文照旧是 [DEL: …]
    lab, _, notes = gg.to_label("bihe. (止) ○ gūwa (訂) goidarabe (aika) (註二) gisun".split())
    assert lab == "bihe. [UNCLEAR] ○ gūwa [UNCLEAR] goidarabe [DEL: aika] gisun"
    assert notes == ["(註二)"]


def test_label_nested_and_cut_brackets():
    # 涂掉的字里套着改第二遍的、后加的
    lab, _, _ = gg.to_label("cooha (tucikengge 【tucimbikengge】 .) tucikengge".split())
    assert lab == "cooha [DEL: tucikengge [DEL2: tucimbikengge] .] tucikengge"
    lab, _, _ = gg.to_label(["(", "[INSERT: gashūbi]", "seme", "unggihe,)", "gashūmbi."])
    assert lab == "[DEL: [INSERT: gashūbi] seme unggihe,] gashūmbi."
    # 涂掉的字跨面：上一面结尾没闭上，下一面开头多一个闭括号
    lab, _, _ = gg.to_label("tebuhe (i boode tebubi".split())
    assert lab == "tebuhe [DEL: i boode tebubi]"
    lab, _, _ = gg.to_label("getuken i ala,) sain bade".split())
    assert lab == "[DEL: getuken i ala,] sain bade"


def test_note_span_cut_inside_paren(monkeypatch):
    # 增添的起止切在括号中间：括号挪到 [INSERT] 外面
    tok = [(w, 10, 1) for w in "baha (duin minggan) duin minggan olji".split()]
    note = {"vol": 2, "type": "added", "page": 10, "start": {"words": "duin minggan)"}, "end": {}}
    monkeypatch.setattr(gg, "find_span", lambda t, n, used: (2, 3))  # 只包 "minggan)"
    out, _ = gg.apply_notes(tok, [note], 2, [])
    lab, _, _ = gg.to_label([w for w, _, _ in out])
    assert lab == "baha [DEL: duin [INSERT: minggan]] duin minggan olji"


def test_split_by_page_blocks():
    assert gg.split_of(73) == gg.split_of(88) == "val"
    assert gg.split_of(72) == gg.split_of(89) == "train"
    assert gg.split_of(None) == ""
    for a, b in gg.VAL_PAGES:  # 整叶进出：a 面单数页起，b 面双数页止
        assert a % 2 == 1 and b % 2 == 0


def test_label_paren_across_words():
    lab, _, _ = gg.to_label("ainambi, (suweni monggoi cooha meni cooha nikan i jasei dolo) ucarabi".split())
    assert lab == "ainambi, [DEL: suweni monggoi cooha meni cooha nikan i jasei dolo] ucarabi"


def test_split_sides_and_broken_folio():
    probs = []
    tok = [(w, 1, 1) for w in "○ ejehe dangse 1/2 cooha be 2/R100b isinjiha R100b/R100a hara R100a/3a ujihe 3b/4a de".split()]
    sides = gg.split_sides(tok, 1, probs)
    assert [(s, " ".join(w)) for s, w, _ in sides] == [
        ("1", "○ ejehe dangse"), ("2", "cooha be"), ("R100b", "isinjiha"), ("R100a", "hara"), ("3a+3b", "ujihe"), ("4a", "de")]
    assert len(probs) == 1 and "3a" in probs[0]["detail"]


def test_side_page_rules():
    bases = {1: 0, 2: 300}
    assert gg.side_page(1, "3a", bases) == 5
    assert gg.side_page(1, "3b", bases) == 6
    assert gg.side_page(1, "45", bases) == 89
    assert gg.side_page(1, "1", bases, blank={1: True, 2: False}) == 2  # 只写一面、字在背面
    assert gg.side_page(1, "B14a", bases) == 327  # B 字头按昃字算
    assert gg.side_page(1, "132a", {1: 0}) == 263 and gg.side_page(1, "132b", {1: 0}) == 265  # 荒字末尾错开，拿识别稿对过
    assert gg.side_page(1, "133", {1: 0}) == 267 and gg.side_page(1, "146", {1: 0}) == 293
    assert gg.side_page(2, "138b", {2: 294}) == 571 and gg.side_page(2, "139a", {2: 294}) == 572 and gg.side_page(2, "139b", {2: 294}) == 570
    assert gg.side_page(1, "R100b", bases) is None  # 别的字母不在这一册


def test_sample_spares_fill_in_order(tmp_path):
    import ocr_sample as os_
    sample = [{"vol": "1", "stem": s, "role": r} for s, r in [("1_001", "main"), ("1_002", "main"), ("1_003", "spare1"), ("1_004", "spare2")]]
    for s in ("1_002", "1_003", "1_004"):
        (tmp_path / f"{s}.txt").write_text("x", encoding="utf-8")
    pages, dropped = os_.chosen(sample, tmp_path, 2)
    assert pages == ["1_002", "1_003"] and dropped == ["1_001"]


def _two_judges(tmp_path):
    """一页两处争议：第 1 处两位裁判一致（省略号写法不同），第 2 处不一致。第 2 行中间有叶码，跨两面。"""
    import json
    d = tmp_path / "d.jsonl"
    rows = [
        {"id": "1_030#0", "page": "1_030", "i1": 0, "i2": 1, "line": 1, "main": "banjaha", "ref": "banjiha",
         "main_nl": 0, "ref_nl": 0, "line_text": "banjaha …… jili"},
        {"id": "1_030#1", "page": "1_030", "i1": 5, "i2": 6, "line": 2, "main": "ungghe", "ref": "unggihe",
         "main_nl": 0, "ref_nl": 0, "line_text": "ungghe 5a/5b gucube"},
    ]
    d.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    a.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [
        {"id": "1_030#0", "main": "banjaha", "ref": "banjiha", "reading": "banjiha ……"},
        {"id": "1_030#1", "main": "ungghe", "ref": "unggihe", "reading": "ungghe"}]), encoding="utf-8")
    b.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [
        {"id": "1_030#0", "main": "banjaha", "ref": "banjiha", "reading": "banjiha ......"},
        {"id": "1_030#1", "main": "ungghe", "ref": "unggihe", "reading": "unggihe"}]), encoding="utf-8")
    return d, a, b


def test_two_judges_conflicts_file(tmp_path):
    import json
    d, a, b = _two_judges(tmp_path)
    out = tmp_path / "c.jsonl"
    oc.main_conflicts(d, a, b, out)
    cs = [json.loads(l) for l in open(out, encoding="utf-8")]
    assert len(cs) == 1  # 省略号写法不同的那处不算不一致
    c = cs[0]
    assert (c["id"], c["vol"], c["book_page"], c["line"], c["gpt"], c["second"]) == ("1_030#1", 1, 7, 2, "ungghe", "unggihe")


def test_conflict_marks_sides(tmp_path):
    """不一致那行上有字的两面都标出来，一致的那面不标。"""
    import json
    d, a, b = _two_judges(tmp_path)
    out = tmp_path / "c.jsonl"
    oc.main_conflicts(d, a, b, out)
    cs = [json.loads(l) for l in open(out, encoding="utf-8")]
    pages = [(7, [l.split() for l in ["3b/4a banjiha …… jili", "ungghe 4a/4b gucube", "ama han 4b/5a ere"]])]
    line_sides, probs = {}, []
    sides = gg.split_sides(gg.tokens(pages), 1, probs, line_sides)
    assert [s for s, _, _ in sides] == ["4a", "4b", "5a"] and probs == []
    cmap, lost = gg.conflict_sides(cs, 1, line_sides)
    assert sorted(cmap) == ["4a", "4b"] and lost == []
    cs[0]["line"] = 9  # 行号对不上任何面的，要报出来
    assert gg.conflict_sides(cs, 1, line_sides) == ({}, cs)


def test_apply_linemap_when_lines_merge(tmp_path):
    """裁定把两行并成一行时，定稿行号会错开；写回要记下对照，冲突按定稿行号找面。"""
    import json
    a, out = tmp_path / "a", tmp_path / "o"
    a.mkdir()
    (a / "1_030.txt").write_text("a b\nc d\ne f\ng h\n", encoding="utf-8")
    d = tmp_path / "d.jsonl"
    d.write_text(json.dumps({"id": "1_030#0", "page": "1_030", "i1": 3, "i2": 8, "line": 2, "main": "c d e f", "ref": "",
                             "main_nl": 1, "ref_nl": 0, "line_text": "c d"}) + "\n", encoding="utf-8")
    r = tmp_path / "r.jsonl"
    r.write_text(json.dumps({"id": "1_030#0", "main": "c d e f", "ref": "", "reading": "c d e f"}) + "\n", encoding="utf-8")
    oc.main_apply(a, d, r, out)
    assert (out / "1_030.txt").read_text(encoding="utf-8") == "a b\nc d e f\ng h\n"
    lm = json.loads((out / "_linemap.json").read_text(encoding="utf-8"))
    assert lm == {"1_030": {"1": 1, "2": 2, "4": 3}}
    assert gg.final_lines({"page": "1_030", "line": 4}, lm) == {3}
    assert gg.final_lines({"page": "1_030", "line": 3}, lm) == {2, 3}  # 整行没了取前后两行
    assert gg.final_lines({"page": "1_031", "line": 3}, lm) == {3}  # 没有对照的页照原样


def test_stats_both_judges(tmp_path):
    import ocr_sample as os_
    d, a, b = _two_judges(tmp_path)
    (tmp_path / "1_030.txt").write_text("banjaha …… jili\nungghe 5a/5b gucube\n", encoding="utf-8")
    one = os_.tally(["1_030"], tmp_path, d, oc.load_rulings(a))
    assert one["1_030"]["main_err"] == 1  # 只看 GPT：banjaha 错
    two = os_.tally(["1_030"], tmp_path, d, oc.load_rulings(a), oc.load_rulings(b))["1_030"]
    assert two["main_err"] == 1 and two["any_err"] == 2 and two["one_err"] == 1  # ungghe 只有一位判错，不算
    assert len(two["conflicts"]) == 1 and two["conflicts"][0][2:] == ("ungghe", "unggihe")


def test_clopper_upper():
    import ocr_sample as os_
    assert abs(os_.clopper_upper(0, 1000) - 0.002991) < 2e-5  # 0 错 1000 词，95% 上限约 3/1000
    assert 0.001 < os_.clopper_upper(1, 1000) < 0.005
