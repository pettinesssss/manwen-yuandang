"""正式翻译脚本的测试：页锁、红线词那条交代、专名表交代、--fix（2026-12-01 加）。"""
import csv
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tr_check as tk  # noqa: E402
import tr_exam_run as tr  # noqa: E402
import tr_run as rn  # noqa: E402


def test_page_lock_same_process(tmp_path):
    with rn.page_lock(tmp_path, "p1") as a:
        assert a
        with rn.page_lock(tmp_path, "p1") as b:
            assert not b                      # 同一页，后到的拿不到
        with rn.page_lock(tmp_path, "p2") as c:
            assert c                          # 别的页不受影响
    with rn.page_lock(tmp_path, "p1") as d:
        assert d                              # 放开以后又能拿


def test_page_lock_freed_when_process_killed(tmp_path):
    code = ("import sys,time;sys.path.insert(0,sys.argv[1]);import tr_run as rn;from pathlib import Path\n"
            "with rn.page_lock(Path(sys.argv[2]),'p1') as ok:\n print(ok,flush=True);time.sleep(60)")
    p = subprocess.Popen([sys.executable, "-c", code, str(Path(rn.__file__).parent), str(tmp_path)],
                         stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "True"
        with rn.page_lock(tmp_path, "p1") as ok:
            assert not ok                     # 另一个进程（另一路）拿着
    finally:
        p.kill()
        p.wait()
    time.sleep(0.2)
    with rn.page_lock(tmp_path, "p1") as ok:
        assert ok                             # 那一路被停了，锁自动放开，不留死锁


def test_redline_rule():
    g = {"must": {"_说明": "x", "wambi": ["殺"], "nikan": ["尼堪", "漢"], "jušen": ["諸申"]}, "ban": {}}
    r = tk.redline_rule(g)
    assert "wambi（wa- 的各种形式都算）：殺" in r
    assert "nikan：尼堪、漢（至少用其中一个）" in r
    assert "jušen（老写法 jusen 也算）：諸申" in r and "_说明" not in r


def test_prompt_has_redline(tmp_path):
    (tmp_path / "input").mkdir()
    (tmp_path / "cards").mkdir()
    for f, t in {"input/k.txt": "han hendume", "input/k.ctx.txt": "（无）", "cards/k.md": "# 卡"}.items():
        (tmp_path / f).write_text(t, encoding="utf-8")
    p = rn.build_prompt(tmp_path, "k")
    assert "{" + "REDLINE}" not in p and "諸申" in p


def test_ask_429_with_json_returns_none(tmp_path, monkeypatch):
    calls = []

    def fake_call_agy(model, prompt, work):
        calls.append(model)
        return ('{"page": "v1_p001"}', {"note": "429"})

    monkeypatch.setattr(tr, "call_agy", fake_call_agy)
    stop = threading.Event()
    res = rn.ask(tmp_path, "v1_p001", "测试交代", "tr", stop)
    assert res is None
    assert stop.is_set()
    assert len(calls) == 1
    rows = list(csv.DictReader((tmp_path / "runlog.csv").open(encoding="utf-8")))
    assert len(rows) == 1 and rows[0]["status"] == "fail" and rows[0]["note"] == "429"


def test_ask_skips_when_stop_set(tmp_path, monkeypatch):
    calls = []

    def fake_call_agy(model, prompt, work):
        calls.append(model)
        stop.set()
        return ("不是 JSON", {"note": ""})

    monkeypatch.setattr(tr, "call_agy", fake_call_agy)
    stop = threading.Event()
    stop.set()
    assert rn.ask(tmp_path, "v1_p001", "测试交代", "tr", stop) is None
    assert len(calls) == 0

    stop = threading.Event()
    assert rn.ask(tmp_path, "v1_p001", "测试交代", "tr", stop) is None
    assert len(calls) == 1


def test_prompt_names_section_only_page_tokens(tmp_path, monkeypatch):
    """交代在查词卡之前加专名表一节，只列本页转写里出现的 NAMES 词；没有就不加。"""
    monkeypatch.setattr(rn, "NAMES", {"han": "汗", "beile": "貝勒", "yehe": "葉赫"})
    (tmp_path / "input").mkdir()
    (tmp_path / "cards").mkdir()
    for f, t in {
        "input/p1.txt": "han* (beile) hendume han",
        "input/p1.ctx.txt": "（无）",
        "cards/p1.md": "# 卡",
        "input/p2.txt": "hendume genehe",
        "input/p2.ctx.txt": "（无）",
        "cards/p2.md": "# 卡",
    }.items():
        (tmp_path / f).write_text(t, encoding="utf-8")

    p1 = rn.build_prompt(tmp_path, "p1")
    assert "## 专名表（照表写）" in p1
    assert p1.index("## 专名表（照表写）") < p1.index("## 查词卡")
    sec = p1[p1.index("## 专名表（照表写）"):p1.index("## 查词卡")]
    assert "han → 汗" in sec and "beile → 貝勒" in sec
    assert sec.count("han → 汗") == 1
    assert "yehe" not in sec and "葉赫" not in sec
    assert "names" in sec and "白话" in sec

    p2 = rn.build_prompt(tmp_path, "p2")
    assert "## 专名表（照表写）" not in p2


def _setup_fix_page(tmp_path, key, name_zh, baihua):
    for sub in ("input", "cards", "out"):
        (tmp_path / sub).mkdir(exist_ok=True)
    (tmp_path / "input" / f"{key}.txt").write_text("han yehe\n", encoding="utf-8")
    (tmp_path / "input" / f"{key}.ctx.txt").write_text("（无）\n", encoding="utf-8")
    (tmp_path / "cards" / f"{key}.md").write_text("# 卡\n", encoding="utf-8")
    card = {
        "page": key,
        "tokens": [
            {"i": 0, "tok": "han", "cands": [{"split": "han", "head": "han"}]},
            {"i": 1, "tok": "yehe", "cands": [{"split": "yehe", "head": "yehe"}]},
        ],
        "words": [
            {"head": "han", "senses": [{"id": "han#1", "def": "汗"}]},
            {"head": "yehe", "senses": [{"id": "yehe#1", "def": "葉赫"}]},
        ],
        "suffixes": [],
        "phrases": [],
    }
    (tmp_path / "cards" / f"{key}.json").write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")
    doc = {
        "page": key,
        "gloss": [
            {"i": 0, "tok": "han", "split": "han", "sense": "han#1", "zh": "汗", "gram": ""},
            {"i": 1, "tok": "yehe", "split": "yehe", "sense": "yehe#1", "zh": name_zh, "gram": ""},
        ],
        "baihua": baihua,
        "notes": [],
        "translit_doubts": [],
        "names": [{"i": 1, "type": "地名", "zh": name_zh}],
    }
    raw = json.dumps(doc, ensure_ascii=False, indent=1)
    (tmp_path / "out" / f"{key}.json").write_text(raw, encoding="utf-8")
    return doc, raw


def test_fix_accepts_fewer_fails_and_preserves_existing_backup(tmp_path, monkeypatch):
    """--fix 新稿不过条数少于旧稿才收：备份旧稿到 before_fix、写 out、追加 pages.jsonl；已有备份不覆盖。"""
    monkeypatch.setattr(rn, "NAMES", {"yehe": "葉赫"})
    monkeypatch.setattr(rn, "GLOSSARY", {"must": {}, "ban": {}})
    _, raw1 = _setup_fix_page(tmp_path, "p1", "野赫", "汗野赫。")
    seen_calls = []

    def fake_ask(d, key, prompt, step, stop):
        seen_calls.append((key, step, prompt))
        return {
            "page": key,
            "gloss": [
                {"i": 0, "tok": "han", "split": "han", "sense": "han#1", "zh": "汗", "gram": ""},
                {"i": 1, "tok": "yehe", "split": "yehe", "sense": "yehe#1", "zh": "葉赫", "gram": ""},
            ],
            "baihua": "汗葉赫。",
            "notes": [],
            "translit_doubts": [],
            "names": [{"i": 1, "type": "地名", "zh": "葉赫"}],
        }

    monkeypatch.setattr(rn, "ask", fake_ask)
    stop = threading.Event()
    rn.fix_page(tmp_path, "p1", stop)

    assert len(seen_calls) == 1
    _, step, prompt = seen_calls[0]
    assert step == "fix"
    assert "## 专名表（照表写）" in prompt and "yehe → 葉赫" in prompt
    assert "## 这一页现在的译文" in prompt and "野赫" in prompt
    assert "## 没过自动检查的问题" in prompt
    assert "照查词卡和专名表把这些问题改好，别的地方不要动，把整页 JSON 重交一遍" in prompt

    assert (tmp_path / "before_fix" / "p1.json").read_text(encoding="utf-8") == raw1
    new_out = json.loads((tmp_path / "out" / "p1.json").read_text(encoding="utf-8"))
    assert new_out["baihua"] == "汗葉赫。"
    pjl = [json.loads(ln) for ln in (tmp_path / "pages.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(pjl) == 1 and pjl[0]["key"] == "p1" and pjl[0]["pass"] is True and pjl[0]["fix"] is True

    # 已有备份不覆盖
    _setup_fix_page(tmp_path, "p2", "野赫", "汗野赫。")
    (tmp_path / "before_fix" / "p2.json").write_text("KEEP_OLD_BACKUP", encoding="utf-8")
    rn.fix_page(tmp_path, "p2", stop)
    assert (tmp_path / "before_fix" / "p2.json").read_text(encoding="utf-8") == "KEEP_OLD_BACKUP"
    assert json.loads((tmp_path / "out" / "p2.json").read_text(encoding="utf-8"))["baihua"] == "汗葉赫。"


def test_fix_rejects_same_fails_and_skips_passing_or_missing(tmp_path, monkeypatch):
    """--fix 新稿不过条数不变（不比旧稿少）时不收、不动 out；已过或缺 out 的页跳过不调 ask。"""
    monkeypatch.setattr(rn, "NAMES", {"yehe": "葉赫"})
    monkeypatch.setattr(rn, "GLOSSARY", {"must": {}, "ban": {}})
    _, raw1 = _setup_fix_page(tmp_path, "p1", "野赫", "汗野赫。")
    _setup_fix_page(tmp_path, "ok", "葉赫", "汗葉赫。")
    called = []

    def fake_ask(d, key, prompt, step, stop):
        called.append(key)
        return {
            "page": key,
            "gloss": [
                {"i": 0, "tok": "han", "split": "han", "sense": "han#1", "zh": "汗", "gram": ""},
                {"i": 1, "tok": "yehe", "split": "yehe", "sense": "yehe#1", "zh": "夜赫", "gram": ""},
            ],
            "baihua": "汗夜赫。",
            "notes": [],
            "translit_doubts": [],
            "names": [{"i": 1, "type": "地名", "zh": "夜赫"}],
        }

    monkeypatch.setattr(rn, "ask", fake_ask)
    stop = threading.Event()
    rn.fix_page(tmp_path, "p1", stop)
    rn.fix_page(tmp_path, "ok", stop)
    rn.fix_page(tmp_path, "missing", stop)

    assert called == ["p1"]
    assert (tmp_path / "out" / "p1.json").read_text(encoding="utf-8") == raw1
    assert not (tmp_path / "before_fix" / "p1.json").exists()
    assert not (tmp_path / "pages.jsonl").exists()


def test_alt_reading_drops_qianlong():
    """拿不准的说明里乾隆本的读法不给翻译看（5.1），只留另一遍识别的读法。"""
    assert rn.alt_reading("第三轮 fonjibui，乾隆本 fonjifi") == "另一遍识别作 fonjibui"
    assert rn.alt_reading("第三轮 没有") == "另一遍识别没有这个词"
    assert rn.alt_reading("乾隆本 ere") == "两遍识别不一样"


def test_orig_pages_marks_doubts_and_skips_unread(tmp_path, monkeypatch):
    f = tmp_path / "03_張字.jsonl"
    rows = [{"page": 9, "vol": 1, "unread": True, "text": "", "spans": []},
            {"page": 10, "vol": 1, "unread": False, "text": "han hendume ere be gaisu",
             "spans": [[0, 3, "S", ""], [4, 11, "U", "第三轮 henduhe，乾隆本 hendume"], [16, 18, "U", "第三轮 没有"]]}]
    f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    monkeypatch.setitem(rn.ORIG, "張字", f)
    ps = rn.book_pages("張字")
    assert [p["key"] for p in ps] == ["p0010"]                     # 没认出来的页不翻
    assert [w["m"] for w in ps[0]["lines"][0]] == ["han", "hendume〔?〕", "ere", "be〔?〕", "gaisu"]
    assert ps[0]["doubts"] == ["hendume：另一遍识别作 henduhe", "be：另一遍识别没有这个词"]
    assert ps[0]["where"] == "1969 年版第 10 页"


def test_prompt_orig_book_marks_and_doubts(tmp_path, monkeypatch):
    """其余各册的交代：记号那节换成原档的涂改记号，查词卡前加"拿不准的词"。"""
    d = tmp_path / "張字"
    monkeypatch.setitem(rn.ORIG, "張字", tmp_path / "x.jsonl")
    (d / "input").mkdir(parents=True)
    (d / "cards").mkdir()
    for f, t in {"input/p0010.txt": "han hendume〔?〕", "input/p0010.ctx.txt": "（无）", "cards/p0010.md": "# 卡",
                 "input/p0010.doubts.txt": "hendume：另一遍识别作 henduhe\n"}.items():
        (d / f).write_text(t, encoding="utf-8")
    p = rn.build_prompt(d, "p0010")
    assert "[DEL: …]" in p and "广禄本" not in p[:p.index("## 文风")]
    assert p.index("## 拿不准的词") < p.index("## 查词卡") and "* hendume：另一遍识别作 henduhe" in p
