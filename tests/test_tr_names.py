"""专名表脚本 tr_names.py 的单元测试（只用自造小词表与假页数据）。"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tr_card as tc  # noqa: E402
import tr_names as tn  # noqa: E402


def _ent(i, head, def_text, forms=(), hom=None):
    return {
        "id": i,
        "head": head,
        "homonym": hom,
        "forms": list(forms),
        "pos": "名",
        "kind": "M",
        "senses": [{"n": 1, "text": def_text, "examples": []}],
    }


SUFS = [{"forms": ["i", "ni"], "no": 0, "desc": "名词领格附加成分：例。", "kind": "noun", "id": "-i/-ni"}]


def test_collect_and_majority_tie():
    pages = [
        (
            "p1",
            {
                "gloss": [{"i": 0, "tok": "Hu\u0304rha"}, {"i": 1, "tok": "Amba"}, {"i": 2, "tok": "Solon"}, {"i": 99, "tok": "Bad"}],
                "names": [
                    {"i": 0, "type": "部落", "zh": "虎爾哈"},
                    {"i": 1, "type": "官名", "zh": "甲"},
                    {"i": 2, "type": "部落", "zh": "索倫"},
                    {"i": 3, "type": "官名", "zh": "错位"},
                ],
            },
        ),
        (
            "p2",
            {
                "gloss": [{"i": 0, "tok": "HŪRHA"}, {"i": 1, "tok": "Amba"}, {"i": 2, "tok": "Solon"}],
                "names": [
                    {"i": 0, "type": "部落", "zh": "呼爾哈"},
                    {"i": 1, "type": "官名", "zh": "乙"},
                    {"i": 2, "type": "部落", "zh": "索倫"},
                ],
            },
        ),
        (
            "p3",
            {
                "gloss": [{"i": 0, "tok": "hūrha"}, {"i": 1, "tok": "solon"}],
                "names": [{"i": 0, "type": "部落", "zh": "虎爾哈"}, {"i": 1, "type": "部落", "zh": "索倫甲"}],
            },
        ),
    ]
    g3_flat = {
        "p1": [{"m": "hūrha", "z": "虎甲"}, {"m": "amba", "z": "大"}, {"m": "solon", "z": "索甲"}, {"m": "bad", "z": "错"}],
        "p2": [{"m": "hūrha", "z": "错页"}],  # 词数对不上，整页跳过广禄本列
    }
    by_mnc, bad_name_i, bad_gloss_i = tn.collect_names(pages, g3_flat)
    assert bad_name_i == 1 and bad_gloss_i == 1
    assert set(by_mnc) == {"hūrha", "amba", "solon"}
    assert by_mnc["hūrha"]["pages"] == ["p1", "p2", "p3"]
    assert by_mnc["hūrha"]["gl_counts"] == Counter({"虎甲": 1})
    assert by_mnc["amba"]["zh_counts"] == Counter({"甲": 1, "乙": 1})

    ix = tc.Index([_ent(0, "hūrha", "部落名。"), _ent(1, "amba", "大。")], SUFS)
    rows = {r["满文"]: r for r in tn.build_rows(by_mnc, ix, Counter({"hūrha": 3, "amba": 2, "solon": 1}))}
    assert rows["hūrha"]["采用写法"] == "虎爾哈" and rows["hūrha"]["页数"] == 3
    assert rows["amba"]["采用写法"] == "甲"  # 一样多取最先出现的页 p1


def _pages_for(tok, zhs):
    """构造一组页面：每个 (页名, 写法) 对应一条专名记录。"""
    grouped = {}
    for page_key, zh in zhs:
        grouped.setdefault(page_key, []).append(zh)
    out = []
    for page_key, zh_list in grouped.items():
        gloss = [{"i": k, "tok": tok} for k in range(len(zh_list))]
        names = [{"i": k, "type": "人名", "zh": z} for k, z in enumerate(zh_list)]
        out.append((page_key, {"gloss": gloss, "names": names}))
    return out


def test_judgment_fixed(tmp_path):
    """3 页以上、采用写法 >= 80%、词典或乾隆本至少一处查到 -> 定，进 names.json。"""
    pages = (
        _pages_for("dictword", [("p1", "甲"), ("p2", "甲"), ("p3", "甲")])
        + _pages_for("qlword", [("p4", "乙"), ("p5", "乙"), ("p6", "乙")])
    )
    by_mnc, _, _ = tn.collect_names(pages)
    ix = tc.Index([_ent(0, "dictword", "词典义。")], SUFS)
    rows = tn.build_rows(by_mnc, ix, Counter({"qlword": 4}))
    by_tok = {r["满文"]: r for r in rows}
    assert by_tok["dictword"]["判定"] == "定" and by_tok["dictword"]["存疑原因"] == ""
    assert by_tok["qlword"]["判定"] == "定" and by_tok["qlword"]["存疑原因"] == ""

    js_path = tmp_path / "names.json"
    tn.write_outputs(rows, js_path, tmp_path / "t.csv", tmp_path / "t.html")
    assert json.loads(js_path.read_text(encoding="utf-8")) == {"dictword": "甲", "qlword": "乙"}


def test_judgment_doubt(tmp_path):
    """3 页以上，不到 80% 或词典乾隆本都查不到 -> 存疑，原因准确且不进 names.json。"""
    pages = (
        _pages_for("multi", [("p1", "丙甲"), ("p2", "丙甲"), ("p3", "丙二")])  # 两个字：单字名另有规则（2026-12-07）
        + _pages_for("missing", [("p1", "丁"), ("p2", "丁"), ("p3", "丁")])
        + _pages_for("bothbad", [("p1", "戊甲"), ("p2", "戊甲"), ("p3", "己甲")])
    )
    by_mnc, _, _ = tn.collect_names(pages)
    ix = tc.Index([_ent(0, "multi", "多写法词。")], SUFS)
    rows = tn.build_rows(by_mnc, ix, Counter({"multi": 2}))
    by_tok = {r["满文"]: r for r in rows}
    assert by_tok["multi"]["判定"] == "存疑" and by_tok["multi"]["存疑原因"] == "写法不统一"
    assert by_tok["missing"]["判定"] == "存疑" and by_tok["missing"]["存疑原因"] == "词典和乾隆本都查不到"
    assert by_tok["bothbad"]["判定"] == "存疑" and by_tok["bothbad"]["存疑原因"] == "写法不统一；词典和乾隆本都查不到"

    js_path = tmp_path / "names.json"
    tn.write_outputs(rows, js_path, tmp_path / "t.csv", tmp_path / "t.html")
    assert json.loads(js_path.read_text(encoding="utf-8")) == {}


def test_ratio_at_80_percent_is_fixed(tmp_path):
    """80% 线上（4/5 = 80%，>= 3 页且词典查到）-> 定，进 names.json。"""
    pages = _pages_for("at80", [("p1", "甲"), ("p2", "甲"), ("p3", "甲"), ("p4", "甲"), ("p5", "乙")])
    by_mnc, _, _ = tn.collect_names(pages)
    ix = tc.Index([_ent(0, "at80", "词典义。")], SUFS)
    rows = tn.build_rows(by_mnc, ix, Counter())
    assert rows[0]["判定"] == "定" and rows[0]["采用写法"] == "甲" and rows[0]["存疑原因"] == ""

    js_path = tmp_path / "names.json"
    tn.write_outputs(rows, js_path, tmp_path / "t.csv", tmp_path / "t.html")
    assert json.loads(js_path.read_text(encoding="utf-8")) == {"at80": "甲"}


def test_ratio_below_80_percent_is_doubt(tmp_path):
    """80% 线下（7/9 = 77.8%，>= 3 页且词典查到）-> 存疑（写法不统一），不进 names.json。"""
    pages = _pages_for(
        "below80",
        [("p1", "甲甲"), ("p1", "甲甲"), ("p2", "甲甲"), ("p2", "甲甲"), ("p3", "甲甲"), ("p3", "甲甲"), ("p4", "甲甲"), ("p4", "乙乙"), ("p5", "乙乙")],
    )
    by_mnc, _, _ = tn.collect_names(pages)
    ix = tc.Index([_ent(0, "below80", "词典义。")], SUFS)
    rows = tn.build_rows(by_mnc, ix, Counter())
    assert rows[0]["判定"] == "存疑" and rows[0]["存疑原因"] == "写法不统一"

    js_path = tmp_path / "names.json"
    tn.write_outputs(rows, js_path, tmp_path / "t.csv", tmp_path / "t.html")
    assert json.loads(js_path.read_text(encoding="utf-8")) == {}


def test_dict_respell_and_qianlong_lookup(tmp_path):
    ix = tc.Index(
        [
            _ent(0, "beise", "诸贝勒。", forms=["beisei"]),
            _ent(1, "šun", "太阳。"),
            _ent(2, "jušen", "诸申。"),
        ],
        SUFS,
    )
    assert tn.lookup_dict(ix, "beise") == ("beise：诸贝勒。", "")
    assert tn.lookup_dict(ix, "beisei") == ("beise：诸贝勒。", "")
    assert tn.lookup_dict(ix, "siun") == ("", "šun：太阳。")
    assert tn.lookup_dict(ix, "jusen") == ("", "jušen：诸申。")
    assert tn.lookup_dict(ix, "zzzz") == ("", "")

    tsv = tmp_path / "manroto_norm.tsv"
    tsv.write_text("loc\tvol\tpage\tline\ttext\tmarks\n1\t1\t1\t1\tjušen? [GAP]? šun šun\t\n", encoding="utf-8")
    ql_counts = tn.load_qianlong_counts(tsv)
    assert ql_counts == Counter({"jušen": 1, "šun": 2})

    tn.qa.set_lexicon(ix)
    assert tn.lookup_qianlong(ql_counts, "šun") == (2, 0)
    assert tn.lookup_qianlong(ql_counts, "jusen") == (0, 1)
    ql_norm = [(qw, c, tn.qa.norm_spell(qw), len(tn.qa.norm_spell(qw))) for qw, c in ql_counts.items()]
    assert tn.lookup_qianlong(ql_counts, "jusen", ql_norm) == (0, 1)


def test_outputs_names_json_csv_html(tmp_path):
    rows = [
        {
            "满文": "alpha",
            "判定": "存疑",
            "存疑原因": "写法不统一",
            "采用写法": "阿",
            "各写法和次数": "阿(2)；啊(1)",
            "类型": "人名",
            "页数": 3,
            "词典原样": "",
            "词典换拼": "",
            "乾隆本原样": 3,
            "乾隆本换拼": 0,
            "广禄本写法": "阿(2)",
            "_occ": 3,
            "_pages": ["p1", "p2", "p3"],
        },
        {
            "满文": "beta",
            "判定": "定",
            "存疑原因": "",
            "采用写法": "贝",
            "各写法和次数": "贝(3)",
            "类型": "地名",
            "页数": 3,
            "词典原样": "beta：地名。",
            "词典换拼": "",
            "乾隆本原样": 5,
            "乾隆本换拼": 0,
            "广禄本写法": "",
            "_occ": 3,
            "_pages": ["p1", "p2", "p3"],
        },
        {
            "满文": "gamma",
            "判定": "未定",
            "存疑原因": "",
            "采用写法": "伽",
            "各写法和次数": "伽(1)",
            "类型": "人名",
            "页数": 1,
            "词典原样": "gamma：人名。",
            "词典换拼": "",
            "乾隆本原样": 2,
            "乾隆本换拼": 0,
            "广禄本写法": "",
            "_occ": 1,
            "_pages": ["p1"],
        },
    ]
    js_path = tmp_path / "names.json"
    csv_path = tmp_path / "names_table.csv"
    html_path = tmp_path / "names_review.html"
    tn.write_outputs(rows, js_path, csv_path, html_path)

    assert json.loads(js_path.read_text(encoding="utf-8")) == {"beta": "贝"}
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        csv_rows = list(csv.DictReader(fh))
    assert list(csv_rows[0].keys()) == tn.COLS
    assert [r["满文"] for r in csv_rows] == ["alpha", "beta", "gamma"]

    html_text = html_path.read_text(encoding="utf-8")
    assert 'class="doubt"' in html_text and "#fff3bf" in html_text
    assert 'r["判定"] === "存疑"' in html_text
    assert "未定 1 个" in html_text
    assert "http://" not in html_text and "https://" not in html_text
    assert html_text.index("alpha") < html_text.index("gamma")


def test_single_page_undecided_not_in_names_json(tmp_path):
    """出现页数不到 3 页（1 页，或 2 页即使出现 3 次）判未定，不进 names.json，且排在存疑后面。"""
    pages = (
        _pages_for("be", [("p1", "白奇策")])
        + _pages_for("twopage", [("p1", "甲"), ("p1", "甲"), ("p2", "甲")])
        + _pages_for("doubtword", [("p1", "丙"), ("p2", "丙"), ("p3", "丁")])
    )
    by_mnc, _, _ = tn.collect_names(pages)
    ix = tc.Index([_ent(0, "be", "宾格助词。"), _ent(1, "twopage", "词。"), _ent(2, "doubtword", "词。")], SUFS)
    rows = tn.build_rows(by_mnc, ix, Counter({"be": 100}))
    by_tok = {r["满文"]: r for r in rows}
    assert by_tok["be"]["判定"] == "未定" and by_tok["be"]["存疑原因"] == ""
    assert by_tok["twopage"]["判定"] == "未定" and by_tok["twopage"]["存疑原因"] == ""
    assert [r["满文"] for r in rows].index("doubtword") < [r["满文"] for r in rows].index("be")

    js_path = tmp_path / "names.json"
    tn.write_outputs(rows, js_path, tmp_path / "t.csv", tmp_path / "t.html")
    assert json.loads(js_path.read_text(encoding="utf-8")) == {}


def test_respell_only_is_doubt(tmp_path):
    """只在词典 old_forms/variants 或乾隆本 spell_eq 查到的：2026-12-07 起不再算存疑（制作人点头），写法统一就定；
    写法不统一、采用写法只一个字的判"单字"，不进 names.json。"""
    pages = (
        _pages_for("siun", [("p1", "日"), ("p2", "日"), ("p3", "日")])  # 词典 old_forms -> šun
        + _pages_for("jusen", [("p1", "諸申"), ("p2", "諸申"), ("p3", "諸申")])  # 词典 variants + 乾隆本 spell_eq -> jušen
        + _pages_for("zan", [("p1", "赞"), ("p2", "赞"), ("p3", "赞")])  # 仅乾隆本 spell_eq -> han
        + _pages_for("mixbad", [("p1", "甲"), ("p2", "甲"), ("p3", "乙")])  # 写法不统一 + 仅词典 variants -> mixbed
        + _pages_for("exactdict", [("p1", "正"), ("p2", "正"), ("p3", "正")])  # 词典原样查到，乾隆本仅换拼 -> 定
    )
    by_mnc, _, _ = tn.collect_names(pages)
    ix = tc.Index(
        [
            _ent(0, "šun", "太阳。"),
            _ent(1, "jušen", "诸申。"),
            _ent(2, "mixbed", "某词。"),
            _ent(3, "exactdict", "正词。"),
        ],
        SUFS,
    )
    rows = tn.build_rows(by_mnc, ix, Counter({"jušen": 4, "han": 7, "exactdikt": 2}))
    by_tok = {r["满文"]: r for r in rows}

    assert by_tok["siun"]["判定"] == "定" and by_tok["siun"]["存疑原因"] == ""
    assert by_tok["siun"]["词典原样"] == "" and by_tok["siun"]["词典换拼"] == "šun：太阳。"
    assert by_tok["siun"]["乾隆本原样"] == 0 and by_tok["siun"]["乾隆本换拼"] == 0

    assert by_tok["jusen"]["判定"] == "定" and by_tok["jusen"]["存疑原因"] == ""
    assert by_tok["jusen"]["词典原样"] == "" and by_tok["jusen"]["词典换拼"] == "jušen：诸申。"
    assert by_tok["jusen"]["乾隆本原样"] == 0 and by_tok["jusen"]["乾隆本换拼"] == 4

    assert by_tok["zan"]["判定"] == "定" and by_tok["zan"]["存疑原因"] == ""
    assert by_tok["zan"]["词典原样"] == "" and by_tok["zan"]["词典换拼"] == ""
    assert by_tok["zan"]["乾隆本原样"] == 0 and by_tok["zan"]["乾隆本换拼"] == 7

    assert by_tok["mixbad"]["判定"] == "单字" and by_tok["mixbad"]["存疑原因"] == "写法不统一"

    assert by_tok["exactdict"]["判定"] == "定" and by_tok["exactdict"]["存疑原因"] == ""
    assert by_tok["exactdict"]["词典原样"] == "exactdict：正词。" and by_tok["exactdict"]["词典换拼"] == ""
    assert by_tok["exactdict"]["乾隆本原样"] == 0 and by_tok["exactdict"]["乾隆本换拼"] == 2

    js_path = tmp_path / "names.json"
    tn.write_outputs(rows, js_path, tmp_path / "t.csv", tmp_path / "t.html")
    assert json.loads(js_path.read_text(encoding="utf-8")) == {"siun": "日", "jusen": "諸申", "zan": "赞", "exactdict": "正"}


def test_bad_name_indices_and_empty_zh_skipped():
    """i 不是整数、越界、gloss[i]['i'] != i、zh 为空的，计数后跳过，不崩也不累加。"""
    pages = [
        (
            "p1",
            {
                "gloss": [{"i": 0, "tok": "han"}, {"i": 99, "tok": "sunja"}],
                "names": [
                    {"i": "0", "type": "官名", "zh": "汗"},
                    {"i": True, "type": "官名", "zh": "汗"},
                    {"i": None, "type": "官名", "zh": "汗"},
                    {"i": -1, "type": "官名", "zh": "汗"},
                    {"i": 2, "type": "官名", "zh": "汗"},
                    {"i": 1, "type": "官名", "zh": "五"},
                    {"i": 0, "type": "官名", "zh": ""},
                    {"i": 0, "type": "官名", "zh": "   "},
                    {"i": 0, "type": "官名", "zh": None},
                    {"i": 0, "type": "官名", "zh": "汗"},
                ],
            },
        ),
    ]
    by_mnc, bad_name_i, bad_gloss_i = tn.collect_names(pages)
    assert bad_name_i == 9 and bad_gloss_i == 1
    assert set(by_mnc) == {"han"}
    assert by_mnc["han"]["occ"] == 1
    assert by_mnc["han"]["zh_counts"] == Counter({"汗": 1})


def test_exclude_list_status_order_and_missing_file(tmp_path):
    """人工排除清单：文件不存在当空；清单里的词判人工排除、不进 names.json、表里排在存疑后未定前。"""
    assert tn.load_exclude(tmp_path / "nope.json") == set()
    ex_file = tmp_path / "names_exclude.json"
    ex_file.write_text(json.dumps(["Sunja", "nirui"], ensure_ascii=False), encoding="utf-8")
    exclude = tn.load_exclude(ex_file)
    assert exclude == {"sunja", "nirui"}

    pages = (
        _pages_for("doubtword", [("p1", "丙"), ("p2", "丙"), ("p3", "丁")])
        + _pages_for("fixedword", [("p1", "甲"), ("p2", "甲"), ("p3", "甲")])
        + _pages_for("sunja", [("p1", "五牛錄額真"), ("p2", "五牛錄額真"), ("p3", "五牛錄額真")])
        + _pages_for("undecided", [("p1", "戊")])
    )
    by_mnc, _, _ = tn.collect_names(pages)
    ix = tc.Index(
        [
            _ent(0, "doubtword", "词。"),
            _ent(1, "fixedword", "词。"),
            _ent(2, "sunja", "五。"),
            _ent(3, "undecided", "词。"),
        ],
        SUFS,
    )
    rows = tn.build_rows(by_mnc, ix, Counter(), exclude=exclude)
    by_tok = {r["满文"]: r for r in rows}
    assert by_tok["sunja"]["判定"] == "人工排除" and by_tok["sunja"]["存疑原因"] == ""
    order = [r["满文"] for r in rows]
    assert order.index("doubtword") < order.index("sunja") < order.index("undecided")

    js_path = tmp_path / "names.json"
    csv_path = tmp_path / "names_table.csv"
    html_path = tmp_path / "names_review.html"
    tn.write_outputs(rows, js_path, csv_path, html_path)
    assert json.loads(js_path.read_text(encoding="utf-8")) == {"fixedword": "甲"}
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        csv_rows = {r["满文"]: r for r in csv.DictReader(fh)}
    assert csv_rows["sunja"]["判定"] == "人工排除"
    html_text = html_path.read_text(encoding="utf-8")
    assert "人工排除 1 个" in html_text and "sunja" in html_text
