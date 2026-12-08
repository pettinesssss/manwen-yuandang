"""广禄本两册复查脚本（tr_recheck.py）的测试。"""
import csv
import json
import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tr_exam_run as tr  # noqa: E402
import tr_recheck as rc  # noqa: E402


def _card_and_glo():
    card = {
        "page": "p1",
        "tokens": [
            {"i": 0, "tok": "han", "cands": [{"split": "han", "kinds": [], "head": "han", "how": "词头"}], "oov": False},
            {"i": 1, "tok": "waha", "cands": [{"split": "wa-ha", "kinds": ["end"], "head": "wambi", "how": "动词"}], "oov": False},
        ],
        "phrases": [],
        "words": [
            {"head": "han", "senses": [{"id": "han#1"}]},
            {"head": "wambi", "senses": [{"id": "wambi#1"}]},
        ],
        "suffixes": [],
    }
    glo = {"must": {"wambi": ["殺"]}, "ban": {}}
    return card, glo


def test_align_words():
    gloss = [{"i": 0, "tok": "han"}, {"i": 1, "tok": "extra"}, {"i": 2, "tok": "waha"}]
    words = [{"m": "han*"}, {"m": "(waha)"}]
    assert rc.align_words(gloss, words) == [(0, 0), (2, 1)]
    same_gloss = [{"i": 0, "tok": "han"}, {"i": 1, "tok": "waha"}]
    assert rc.align_words(same_gloss, words) == [(0, 0), (1, 1)]


def test_is_diff_and_score_names():
    assert rc.is_diff("記下的", "殺的") is True   # 去掉「的」后无相同字 -> 不一样
    assert rc.is_diff("於上", "上面") is False    # 去掉「於」后共有「上」 -> 一样
    assert rc.is_diff("把", "將") is None         # 去掉虚词后为空 -> 不计入比较

    g3_page = {"key": "p1", "lines": [[
        {"m": "han", "z": "汗"},
        {"m": "be", "z": "把"},
        {"m": "bujantai", "z": "布占泰"},
        {"m": "waha", "z": "砍了"},
    ]]}
    tr_doc = {
        "page": "p1",
        "gloss": [
            {"i": 0, "tok": "han", "zh": "汗"},
            {"i": 1, "tok": "be", "zh": "將"},
            {"i": 2, "tok": "bujantai", "zh": "卜展太"},
            {"i": 3, "tok": "waha", "zh": "殺了"},
        ],
        "names": [{"i": 2, "type": "人名", "zh": "卜展太"}],
    }
    res = rc.score_page("huang", g3_page, tr_doc)
    assert res["compared"] == 3
    assert res["diff"] == 2
    assert res["name_diff"] == 1
    assert [d["i"] for d in res["diffs"]] == [2, 3]


def test_rank_pages_ceil_top10(tmp_path):
    items = [{"page": f"p{i:02d}", "book": "huang" if i % 2 == 0 else "ze",
              "compared": 10, "diff": i, "name_diff": 0, "score": i / 10.0, "diffs": []}
             for i in range(11)]
    ranked = rc.rank_pages(items)
    assert [r["page"] for r in ranked[:2]] == ["p10", "p09"]
    assert sum(r["selected"] for r in ranked) == 2  # ceil(11 * 0.1) = 2
    csv_path = tmp_path / "rank.csv"
    rc.write_rank_csv(ranked, csv_path)
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    assert len(rows) == 11
    assert rows[0]["page"] == "p10" and rows[0]["selected"] == "1" and rows[2]["selected"] == "0"


def test_copied_span():
    old_zh = "那時淑勒汗親自領兵前去攻打烏拉城池，大敗敵軍凱旋而歸。"
    old_bh = "那時候淑勒汗親自帶兵打烏拉城。"  # 「淑勒汗親自」5 字，不足 8 字
    assert rc.copied_span("領兵前去攻打烏", old_zh, old_bh) == ""             # 只有 7 字不算
    assert rc.copied_span("他領兵前去攻打烏拉城，打贏了。", old_zh, old_bh) == "領兵前去攻打烏拉城"
    # 旧白话里已有连续 >=8 字相同片段不算照抄
    long_old_bh = "那時淑勒汗親自領兵前去攻打烏拉，另外打了一仗。"
    assert rc.copied_span("那時淑勒汗親自領兵前去攻打烏拉，結束了。", old_zh, long_old_bh) == ""
    # 旧白话已有前面一段，新白话另抄了后面 8 字，仍要检出
    assert rc.copied_span("那時淑勒汗親自領兵前去攻打烏拉，大敗敵軍凱旋而歸。", old_zh, long_old_bh) == "大敗敵軍凱旋而歸"


def _setup_run(tmp_path, key="v1_p024", book="huang"):
    d = tmp_path / book
    for sub in ("input", "cards", "out"):
        (d / sub).mkdir(parents=True)
    (d / "input" / f"{key}.txt").write_text("han waha", encoding="utf-8")
    (d / "input" / f"{key}.ctx.txt").write_text("（无）", encoding="utf-8")
    (d / "cards" / f"{key}.md").write_text("# 卡", encoding="utf-8")
    card, glo = _card_and_glo()
    card["page"] = key
    (d / "cards" / f"{key}.json").write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")
    old_tr = {
        "page": key,
        "gloss": [
            {"i": 0, "tok": "han", "split": "han", "sense": "han#1", "zh": "首領", "gram": ""},
            {"i": 1, "tok": "waha", "split": "wa-ha", "sense": "wambi#1", "zh": "殺了", "gram": ""},
        ],
        "baihua": "首領殺了敵人。",
        "notes": [],
        "translit_doubts": [],
        "names": [],
    }
    (d / "out" / f"{key}.json").write_text(json.dumps(old_tr, ensure_ascii=False), encoding="utf-8")
    g3_page = {"key": key, "zh": "汗殺了那個叛逃的敵人並且燒毀寨子。"}
    row = {"page": key, "book": book, "compared": 2, "diff": 1, "name_diff": 0, "score": 0.5,
           "diffs": [{"i": 0, "tok": "han", "ours": "首領", "old": "汗"}]}
    return d, glo, old_tr, g3_page, row


def test_recheck_accept_and_reject(tmp_path, monkeypatch):
    d, glo, old_tr, g3_page, row = _setup_run(tmp_path)
    calls = []

    # 1) 不收：新不过条数比旧多（waha 丢了紅線字「殺」）
    def fake_ask_more_fails(dd, key, prompt, stop):
        calls.append(key)
        return {**old_tr, "gloss": [old_tr["gloss"][0], {**old_tr["gloss"][1], "zh": "處置"}],
                "recheck": [{"i": 0, "choice": "甲", "why": "试"}]}

    monkeypatch.setattr(rc, "ask_recheck", fake_ask_more_fails)
    rc.recheck_page(row, g3_page, threading.Event(), tmp_path, glo, {})
    rec1 = json.loads((tmp_path / "recheck" / "v1_p024.json").read_text(encoding="utf-8"))
    assert rec1["accepted"] is False and rec1["new_fails"] == 1 and rec1["old_fails"] == 0
    assert json.loads((d / "out" / "v1_p024.json").read_text(encoding="utf-8")) == old_tr
    assert not (d / "before_recheck" / "v1_p024.json").exists()

    # 已有 run/recheck/<页>.json 时应跳过，不再调 ask_recheck
    rc.recheck_page(row, g3_page, threading.Event(), tmp_path, glo, {})
    assert len(calls) == 1

    # 2) 不收：白话照抄旧汉译 8 字以上
    (tmp_path / "recheck" / "v1_p024.json").unlink()
    monkeypatch.setattr(rc, "ask_recheck", lambda dd, key, prompt, stop: {
        **old_tr, "baihua": "汗殺了那個叛逃的敵人。", "recheck": [{"i": 0, "choice": "乙", "why": "照旧"}]
    })
    rc.recheck_page(row, g3_page, threading.Event(), tmp_path, glo, {})
    rec2 = json.loads((tmp_path / "recheck" / "v1_p024.json").read_text(encoding="utf-8"))
    assert rec2["accepted"] is False and "照抄" in rec2["reject_reason"]

    # 3) 收：不过条数不增加且无照抄
    (tmp_path / "recheck" / "v1_p024.json").unlink()
    choices = rc.shuffle_choices("v1_p024", row["diffs"])
    old_label = "甲" if choices[0]["who"]["甲"] == "old" else "乙"
    monkeypatch.setattr(rc, "ask_recheck", lambda dd, key, prompt, stop: {
        **old_tr, "gloss": [{**old_tr["gloss"][0], "zh": "汗"}, old_tr["gloss"][1]],
        "baihua": "汗親手殺了敵人。", "recheck": [{"i": 0, "choice": old_label, "why": "当译作汗"}]
    })
    rc.recheck_page(row, g3_page, threading.Event(), tmp_path, glo, {})
    rec3 = json.loads((tmp_path / "recheck" / "v1_p024.json").read_text(encoding="utf-8"))
    assert rec3["accepted"] is True and rec3["source_counts"]["旧译"] == 1
    assert json.loads((d / "before_recheck" / "v1_p024.json").read_text(encoding="utf-8")) == old_tr
    new_saved = json.loads((d / "out" / "v1_p024.json").read_text(encoding="utf-8"))
    assert new_saved["baihua"] == "汗親手殺了敵人。" and "recheck" not in new_saved
    last_line = json.loads((d / "pages.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert last_line["key"] == "v1_p024" and last_line["recheck"] is True


def test_shuffle_choices_deterministic():
    diffs = [{"i": k, "tok": f"w{k}", "ours": f"我{k}", "old": f"旧{k}"} for k in range(20)]
    a = rc.shuffle_choices("v2_p240", diffs)
    b = rc.shuffle_choices("v2_p240", diffs)
    assert a == b
    assert any(x["who"]["甲"] == "ours" for x in a) and any(x["who"]["甲"] == "old" for x in a)


def test_ask_recheck_raw_and_retry(tmp_path, monkeypatch):
    d = tmp_path / "ze"
    d.mkdir()
    calls = []
    replies = [("不是 JSON", {"note": ""}), ('{"page": "v2_p240"}', {"note": ""})]

    def fake_call_agy(model, prompt, work):
        calls.append((model, prompt, work))
        return replies[len(calls) - 1]

    monkeypatch.setattr(tr, "call_agy", fake_call_agy)
    stop = threading.Event()
    res = rc.ask_recheck(d, "v2_p240", "测试交代", stop)
    assert res == {"page": "v2_p240"}
    assert len(calls) == 2
    assert all(m == rc.RECHECK_MODEL == "gemini-4-neon-high" for m, _, _ in calls)
    assert (d / "raw" / "v2_p240.recheck1.txt").read_text(encoding="utf-8") == "不是 JSON"
    assert (d / "raw" / "v2_p240.recheck2.txt").read_text(encoding="utf-8") == '{"page": "v2_p240"}'
    assert not stop.is_set()
    rows = list(csv.DictReader((d / "runlog.csv").open(encoding="utf-8")))
    assert len(rows) == 1
    assert rows[0]["page"] == "v2_p240" and rows[0]["step"] == "recheck" and rows[0]["status"] == "ok"


def test_ask_recheck_429_stops(tmp_path, monkeypatch):
    d = tmp_path / "ze"
    d.mkdir()
    calls = []

    def fake_call_agy(model, prompt, work):
        calls.append(model)
        return ("RESOURCE_EXHAUSTED", {"note": "429"})

    monkeypatch.setattr(tr, "call_agy", fake_call_agy)
    stop = threading.Event()
    res = rc.ask_recheck(d, "v2_p240", "测试交代", stop)
    assert res is None
    assert len(calls) == 1
    assert stop.is_set()
    assert (d / "raw" / "v2_p240.recheck1.txt").read_text(encoding="utf-8") == "RESOURCE_EXHAUSTED"
    assert not (d / "raw" / "v2_p240.recheck2.txt").exists()
    rows = list(csv.DictReader((d / "runlog.csv").open(encoding="utf-8")))
    assert len(rows) == 1
    assert rows[0]["step"] == "recheck" and rows[0]["status"] == "fail" and rows[0]["note"] == "429"


def test_rank_pages_tie_on_cutoff():
    scores = [0.9, 0.5, 0.5, 0.4, 0.3, 0.2, 0.2, 0.1, 0.1, 0.05, 0.0]
    items = [{"page": f"p{i:02d}", "book": "huang", "compared": 10, "diff": i,
              "name_diff": 0, "score": s, "diffs": []} for i, s in enumerate(scores)]
    ranked = rc.rank_pages(items)
    selected = [r["page"] for r in ranked if r["selected"]]
    assert selected == ["p00", "p01", "p02"]
    assert ranked[3]["selected"] is False


def test_build_recheck_prompt_style_rule(tmp_path):
    d, _, old_tr, g3_page, row = _setup_run(tmp_path)
    choices = rc.shuffle_choices(row["page"], row["diffs"])
    prompt = rc.build_recheck_prompt(d, row["page"], old_tr, choices, g3_page["zh"])
    assert "文白不同" in prompt
    assert '一律选"都可"' in prompt
    assert '不要因为"偏文言"或"更口语"选一边' in prompt
    assert "旧译只看意思" in prompt


def test_recheck_rerun_uses_before_recheck_as_old_tr(tmp_path, monkeypatch):
    d, glo, old_tr, g3_page, row = _setup_run(tmp_path)
    # 模拟上次已备份原稿、已覆盖 out（且覆盖稿有 1 条检查不过）、但还没写 run/recheck/<页>.json
    (d / "before_recheck").mkdir(parents=True, exist_ok=True)
    (d / "before_recheck" / "v1_p024.json").write_text(json.dumps(old_tr, ensure_ascii=False), encoding="utf-8")
    overwritten = {
        **old_tr,
        "gloss": [old_tr["gloss"][0], {**old_tr["gloss"][1], "zh": "處置"}],
        "baihua": "已被覆蓋的半途新稿。",
    }
    (d / "out" / "v1_p024.json").write_text(json.dumps(overwritten, ensure_ascii=False), encoding="utf-8")

    seen_prompts = []

    def fake_ask(dd, key, prompt, stop):
        seen_prompts.append(prompt)
        return {
            **old_tr,
            "gloss": [{**old_tr["gloss"][0], "zh": "汗"}, old_tr["gloss"][1]],
            "baihua": "汗親手殺了敵人。",
            "recheck": [{"i": 0, "choice": "都可", "why": "重跑"}],
        }

    monkeypatch.setattr(rc, "ask_recheck", fake_ask)
    rc.recheck_page(row, g3_page, threading.Event(), tmp_path, glo, {})
    assert len(seen_prompts) == 1
    assert "首領殺了敵人。" in seen_prompts[0]
    assert "已被覆蓋的半途新稿。" not in seen_prompts[0]
    rec = json.loads((tmp_path / "recheck" / "v1_p024.json").read_text(encoding="utf-8"))
    assert rec["accepted"] is True and rec["old_fails"] == 0 and rec["new_fails"] == 0
    assert json.loads((d / "before_recheck" / "v1_p024.json").read_text(encoding="utf-8")) == old_tr
    assert json.loads((d / "out" / "v1_p024.json").read_text(encoding="utf-8"))["baihua"] == "汗親手殺了敵人。"


def test_recheck_atomic_writes_and_order(tmp_path, monkeypatch):
    d, glo, old_tr, g3_page, row = _setup_run(tmp_path)
    replaces = []
    real_replace = os.replace

    def spy_replace(src, dst):
        dst_p = Path(dst)
        if dst_p == d / "out" / "v1_p024.json":
            assert not (d / "pages.jsonl").exists()
        if dst_p == tmp_path / "recheck" / "v1_p024.json":
            assert (d / "pages.jsonl").exists()
        replaces.append((Path(src), dst_p))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy_replace)
    monkeypatch.setattr(rc, "ask_recheck", lambda dd, key, prompt, stop: {
        **old_tr,
        "baihua": "汗親手殺了敵人。",
        "recheck": [{"i": 0, "choice": "都可", "why": "ok"}],
    })
    rc.recheck_page(row, g3_page, threading.Event(), tmp_path, glo, {})
    expected_dsts = [
        d / "before_recheck" / "v1_p024.json",
        d / "out" / "v1_p024.json",
        tmp_path / "recheck" / "v1_p024.json",
    ]
    assert [dst for _, dst in replaces] == expected_dsts
    assert all(src.parent == dst.parent and src.name != dst.name for src, dst in replaces)
    for folder in (d / "before_recheck", d / "out", tmp_path / "recheck"):
        assert not list(folder.glob("*.tmp"))


def test_ask_recheck_429_with_json_returns_none(tmp_path, monkeypatch):
    d = tmp_path / "ze"
    d.mkdir()
    calls = []

    def fake_call_agy(model, prompt, work):
        calls.append(model)
        return ('{"page": "v2_p240"}', {"note": "429"})

    monkeypatch.setattr(tr, "call_agy", fake_call_agy)
    stop = threading.Event()
    res = rc.ask_recheck(d, "v2_p240", "测试交代", stop)
    assert res is None
    assert stop.is_set()
    assert len(calls) == 1
    rows = list(csv.DictReader((d / "runlog.csv").open(encoding="utf-8")))
    assert len(rows) == 1 and rows[0]["status"] == "fail" and rows[0]["note"] == "429"


def test_ask_recheck_skips_when_stop_set(tmp_path, monkeypatch):
    d = tmp_path / "ze"
    d.mkdir()
    calls = []

    def fake_call_agy(model, prompt, work):
        calls.append(model)
        stop.set()
        return ("不是 JSON", {"note": ""})

    monkeypatch.setattr(tr, "call_agy", fake_call_agy)
    # 1) 进函数前已置位：一次也不请求
    stop = threading.Event()
    stop.set()
    assert rc.ask_recheck(d, "v2_p240", "测试交代", stop) is None
    assert len(calls) == 0

    # 2) 第一次请求后停批标志置位：不再做第二次重试
    stop = threading.Event()
    assert rc.ask_recheck(d, "v2_p240", "测试交代", stop) is None
    assert len(calls) == 1


def test_recheck_malformed_and_duplicate_list(tmp_path, monkeypatch):
    d, glo, old_tr, g3_page, row = _setup_run(tmp_path)
    choices = rc.shuffle_choices("v1_p024", row["diffs"])
    old_label = "甲" if choices[0]["who"]["甲"] == "old" else "乙"
    bad_list = [
        {"i": [], "choice": "甲", "why": "列表词号"},
        {"i": "0", "choice": "甲", "why": "字符串词号"},
        {"i": False, "choice": "甲", "why": "布尔词号"},
        {"i": 99, "choice": "都可", "why": "不在分歧里"},
        "不是字典",
        {"i": 0, "choice": old_label, "why": "第一条有效"},
        {"i": 0, "choice": "都可", "why": "重复第二条"},
    ]
    monkeypatch.setattr(rc, "ask_recheck", lambda dd, key, prompt, stop: {
        **old_tr,
        "baihua": "汗親手殺了敵人。",
        "recheck": bad_list,
    })
    rc.recheck_page(row, g3_page, threading.Event(), tmp_path, glo, {})
    rec = json.loads((tmp_path / "recheck" / "v1_p024.json").read_text(encoding="utf-8"))
    assert rec["accepted"] is True
    assert rec["counts"] == {"甲": int(old_label == "甲"), "乙": int(old_label == "乙"), "都可": 0, "都不对": 0}
    assert rec["source_counts"] == {"定稿": 0, "旧译": 1, "都可": 0, "都不对": 0}
    assert len(rec["picked_old"]) == 1 and rec["picked_old"][0]["why"] == "第一条有效"
    assert rec["recheck_skipped"] == 6


def test_copied_span_simplified_traditional():
    old_zh = "那時淑勒汗親自領兵前去攻打烏拉城池，大敗敵軍凱旋而歸。"
    old_bh = "那時候淑勒汗親自帶兵打烏拉城。"
    assert rc.copied_span("他大败敌军凯旋而归。", old_zh, old_bh) == "大敗敵軍凱旋而歸"
    assert rc.copied_span("大敗敵軍、凯旋而歸。", old_zh, old_bh) == "大敗敵軍凱旋而歸"
    assert rc.copied_span("大敗敵軍凱旋而歸。", old_zh, "先前已经大败敌军凯旋而归。") == ""
    assert rc.copied_span("大敗敵軍凱旋而歸。", "大败敌军凯旋而归", old_bh) == "大敗敵軍凱旋而歸"
