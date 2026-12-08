"""检查脚本的测试。卡和译文都是自造的，汉字用占位字（数目字除外，检查要认它）。"""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tr_check as ck  # noqa: E402


def tok(i, t, *heads, split=None):
    return {"i": i, "tok": t, "cands": [{"split": split or t, "kinds": [], "head": h, "how": "词头"} for h in heads],
            "oov": not heads}


CARD = {
    "page": "t",
    "tokens": [tok(0, "sunja", "sunja"), tok(1, "nikan", "nikan"), tok(2, "be", "be"),
               tok(3, "waha", "wambi", split="wa-ha"), tok(4, "fulahūn", "fulahūn"), tok(5, "ulgiyan", "ulgiyan"),
               tok(6, "bujantai")],
    "phrases": [],
    "words": [{"head": h, "senses": [{"id": f"{h}#1"}]} for h in ("sunja", "nikan", "wambi", "fulahūn", "ulgiyan")],
    "suffixes": [{"id": "-be(2)", "desc": "名词宾格附加成分"}],
}
GLO = {"must": {"_说明": "", "wambi": ["殺"], "nikan": ["尼堪", "漢"]},
       "ban": {"_说明": "", "正法": [], "上諭": ["hese"]}}
GOOD = {"gloss": [{"i": 0, "tok": "sunja", "sense": "sunja#1", "zh": "五"},
                  {"i": 1, "tok": "nikan", "sense": "nikan#1", "zh": "尼堪"},
                  {"i": 2, "tok": "be", "sense": "-be(2)", "zh": "把"},
                  {"i": 3, "tok": "waha", "sense": "wambi#1", "zh": "殺了"},
                  {"i": 4, "tok": "fulahūn", "sense": "fulahūn#1", "zh": "丁"},
                  {"i": 5, "tok": "ulgiyan", "sense": "ulgiyan#1", "zh": "亥"},
                  {"i": 6, "tok": "bujantai", "sense": "词典外", "why": "人名", "zh": "布占泰"}],
        "baihua": "丁亥年，殺了五個尼堪，布占泰。", "names": [{"i": 6, "type": "人名", "zh": "布占泰"}], "notes": []}


def fails(tr, names=None):
    return [p["type"] for p in ck.check(CARD, tr, GLO, names)["problems"] if p["fail"]]


def bad(f):
    t = copy.deepcopy(GOOD)
    f(t)
    return fails(t)


def test_good_passes():
    assert ck.check(CARD, GOOD, GLO)["pass"]


def test_each_rule_catches():
    assert bad(lambda t: t["gloss"].pop(3)) == ["漏译"]
    assert "数目" in bad(lambda t: t.update(baihua=t["baihua"].replace("五", "")))
    assert "干支" in bad(lambda t: t.update(baihua=t["baihua"].replace("丁亥", "")))
    t = copy.deepcopy(GOOD)                                                       # 别的词的义项：只提醒，不算不过
    t["gloss"][1].update(sense="wambi#1")
    rep = ck.check(CARD, t, GLO)
    assert rep["pass"] and any(p["type"] == "义项" and not p["fail"] for p in rep["problems"])
    assert bad(lambda t: t["gloss"][1].update(sense="x#9")) == ["义项"]          # 卡里没有
    assert bad(lambda t: t["gloss"][6].update(why="")) == ["义项"]               # 词典外没理由
    assert bad(lambda t: t["gloss"][3].update(zh="處置")) == ["红线"]
    assert bad(lambda t: t.update(baihua=t["baihua"] + "正法。")) == ["红线"]
    assert bad(lambda t: t.update(baihua=t["baihua"] + "上谕。")) == ["红线", "简体字"]  # 简体写法也查
    assert "专名" in bad(lambda t: t.update(baihua=t["baihua"].replace("布占泰", "")))
    assert bad(lambda t: t["gloss"][1].update(zh="汉人")) == ["简体字"]


def test_names_table_and_wenyan():
    assert fails(GOOD, {"bujantai": "布占台"}) == ["专名", "专名"]
    t = copy.deepcopy(GOOD)
    t["baihua"] = "之乎者也矣焉" + t["baihua"]
    r = ck.check(CARD, t, GLO)
    assert r["pass"] and [p["type"] for p in r["problems"]] == ["文言腔"]


def test_dummy_shape():
    card = copy.deepcopy(CARD)
    card["words"] = [{"head": "sunja", "senses": [{"id": "sunja#1", "def": "五：例。"}]}]
    d = ck.dummy(card)
    assert [g["tok"] for g in d["gloss"]] == [t["tok"] for t in CARD["tokens"]]
    assert d["gloss"][0]["zh"] == "五" and d["gloss"][1]["sense"] == "词典外"


def test_norm_sense():
    assert ck.norm_sense("詞典外") == "词典外"
    assert ck.norm_sense("词尾-i") == "-i" and ck.norm_sense("`-be(2)`") == "-be(2)"
    assert ck.norm_sense("hendumbi#1") == "hendumbi#1"


def test_mentioned_and_simplified():
    assert ck.mentioned("黃（戊）", "戊申年") and ck.mentioned("淑勒汗（聰明汗）", "聰明汗說")
    assert not ck.mentioned("布占泰", "汗說")
    assert "群" not in ck.SIMPLIFIED and "峰" not in ck.SIMPLIFIED and "杀" in ck.SIMPLIFIED and "后" not in ck.SIMPLIFIED


def test_names_table_skips_unreported_word():
    """译文没把这个词报成专名时，专名表不查它。"""
    assert fails(GOOD, {"sunja": "五牛錄額真", "be": "白奇策", "bujantai": "布占泰"}) == []
    # 同一个词同一页出现两次：一次未报成专名（不当专名查），一次报成专名（照表查）
    card = {
        "page": "t2",
        "tokens": [tok(0, "minggan", "minggan"), tok(1, "minggan", "minggan")],
        "phrases": [],
        "words": [{"head": "minggan", "senses": [{"id": "minggan#1"}]}],
        "suffixes": [],
    }
    tr = {
        "gloss": [
            {"i": 0, "tok": "minggan", "sense": "minggan#1", "zh": "千"},
            {"i": 1, "tok": "minggan", "sense": "词典外", "why": "人名", "zh": "明安"},
        ],
        "baihua": "一千人，明安。",
        "names": [{"i": 1, "type": "人名", "zh": "明安"}],
        "notes": [],
    }
    assert ck.check(card, tr, GLO, {"minggan": "明安"})["pass"]
    tr_bad = copy.deepcopy(tr)
    tr_bad["gloss"][1]["zh"] = "明按"
    tr_bad["names"][0]["zh"] = "明按"
    tr_bad["baihua"] = "一千人，明按。"
    rep = ck.check(card, tr_bad, GLO, {"minggan": "明安"})
    fail_msgs = [p["msg"] for p in rep["problems"] if p["fail"]]
    assert len(fail_msgs) == 2 and all("第 1 词" not in m for m in fail_msgs) and any("第 2 词" in m for m in fail_msgs)


def test_names_table_matches_reported_name_over_gloss():
    """逐词汉义带语法字、但 names 报的专名和表一致时，不应报错。"""
    card = {
        "page": "t3",
        "tokens": [tok(0, "yehei", "yehe", split="yehe-i")],
        "phrases": [],
        "words": [{"head": "yehe", "senses": [{"id": "yehe#1"}]}],
        "suffixes": [],
    }
    tr = {
        "gloss": [{"i": 0, "tok": "yehei", "sense": "yehe#1", "zh": "葉赫的"}],
        "baihua": "葉赫的人。",
        "names": [{"i": 0, "type": "部落", "zh": "葉赫"}],
        "notes": [],
    }
    rep = ck.check(card, tr, GLO, {"yehei": "葉赫"})
    assert rep["pass"] and rep["problems"] == []
    # 两边都过 S2T.convert 后相等也算对
    assert ck.check(card, tr, GLO, {"yehei": "叶赫"})["pass"]


def test_names_table_catches_reported_name_mismatch():
    """names 报的专名和表不一致时应报错，即使逐词汉义和表一致。"""
    card = {
        "page": "t4",
        "tokens": [tok(0, "yehei", "yehe", split="yehe-i")],
        "phrases": [],
        "words": [{"head": "yehe", "senses": [{"id": "yehe#1"}]}],
        "suffixes": [],
    }
    tr = {
        "gloss": [{"i": 0, "tok": "yehei", "sense": "yehe#1", "zh": "葉赫"}],
        "baihua": "葉赫部的人。",
        "names": [{"i": 0, "type": "部落", "zh": "葉赫部"}],
        "notes": [],
    }
    rep = ck.check(card, tr, GLO, {"yehei": "葉赫"})
    assert not rep["pass"]
    fails_ = [(p["type"], p["msg"]) for p in rep["problems"] if p["fail"]]
    assert fails_ == [("专名", "第 1 词 yehei 专名表写「葉赫」，译文报的是「葉赫部」")]
