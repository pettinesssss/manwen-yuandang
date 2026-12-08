import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import xmh_parse as xp  # noqa: E402


def test_mollendorff_table():
    cases = {
        "zhoombi": "joombi", "chooha": "cooha", "shanggiyan": "šanggiyan", "akuu": "akū",
        "zeng": "dzeng", "cai": "ts'ai", "rrin": "žin", "niowanggiyan": "niowanggiyan",
        "gas'ha": "gasha", "os'hon": "oshon", "hhan": "h'an", "zhyn": "jyn", "chyn": "c'yn",
    }
    for raw, want in cases.items():
        assert xp.to_mollendorff(raw) == want, raw


def test_examples_split_and_source_fix():
    xp.src_fixes.clear()
    # 汉字一律用占位字，词典有版权，原文不进 git
    text = ("释义：zhorire simhun 词组。 gashan i niyalma zhorime, ere siyang guwe "
            "hafan kai sehe. 《11·聊》甲曰：“乙也。” a be tolo. 《10·龙》丙丁！"
            " alime gaiha.《47·档》戊己。 yamzhi chimari zhafa〔?r〕a. 《12·二》庚辛。")
    exs = xp.examples(text)
    assert [x["src"] for x in exs] == ["11·聊", "10·尼", "48·档", "12·三"]
    assert exs[0]["mnc"] == "gašan i niyalma jorime, ere siyang guwe hafan kai sehe."
    assert exs[0]["zh"] == "甲曰：“乙也。”"
    assert exs[1]["mnc_raw"] == "a be tolo."
    assert exs[3]["mnc_raw"].endswith("zhafa〔?r〕a.")
    assert "《10·龙》→《10·尼》" in xp.src_fixes and "《47·档》→《48·档》" in xp.src_fixes
    # 整词拿不准的标记不截断满文
    exs = xp.examples("释义。 yuwan wai emgeri donzhire〔?zhakade〕 uzhui ninggunde akzhan guwehe gese.《10·龙》壬癸。")
    assert exs[0]["mnc_raw"].startswith("yuwan wai")


def test_head_and_senses():
    head, hom, forms, pos, rest = xp.parse_head("**zhoombi,zhoo** [及]❶停止。❷作罢。")
    assert (head, hom, forms, pos) == ("zhoombi", None, ["zhoo"], "及")
    assert [s["n"] for s in xp.split_senses(rest, xp.MAIN_SENSE)] == [1, 2]
    head, hom, *_ = xp.parse_head("**zhorho**^2 [名]见下：")
    assert (head, hom) == ("zhorho", 2)
    # 加粗拆成两段、词头外跟变化形式、^2 后多个点、词头前杂符号
    assert xp.parse_head("**aha**^1**,-si** [名]❶奴仆。")[:4] == ("aha", 1, ["-si"], "名")
    assert xp.parse_head("**bambi**^2,**~ngka**,~bandara [及]盗洞。")[:4] == ("bambi", 2, ["~ngka", "~bandara"], "及")
    assert xp.parse_head("**bitubembi**^2. [及]沿边儿。")[3] == "及"
    assert xp.parse_head("**niorombi**^1，**-ko** [不及]发青。")[:4] == ("niorombi", 1, ["-ko"], "不及")
    assert xp.parse_head("**genggen** . [形]柔。")[3] == "形"
    assert xp.parse_head("**olo**〔?'〕 [名]线麻。")[3] == "名"
    assert xp.parse_head("\\***dade**^2 [连]而且。")[:2] == ("dade", 2)
    assert xp.parse_head("**han i araha****bithe** 《书名》。")[0] == "han i araha bithe"
    xp.POS_LABELS.add("名")
    assert xp.parse_head("**algin**^2 〔名〕公水獭。")[3] == "名"
    assert xp.parse_head("**x** 〔?猜〕释义。")[3] == ""


def test_fix_latin():
    xp.alien_hits.clear()
    assert xp.fix_latin("menggün menggūn forgoshorо forgoshoﬁ akøø ǯhaka 银子 1·实") == \
        "menggun menggun forgoshoro forgoshofi akuu zhaka 银子 1·实"
    assert xp.fix_latin("gირatungga", 462) == "g〔?〕atungga" and xp.alien_hits == [(462, "gირatungga")]
