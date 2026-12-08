"""原档日期换公历的测试（标准答案除注明外均经中研院两千年中西历转换核对）。"""
import datetime
import sys
import warnings
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import date_conv as dc  # noqa: E402

d = datetime.date


def test_eras_and_parallel_years():
    # 中研院核对：四个年号及 1616-1620 萬曆/天命并行、1636 天聰/崇德改元
    assert dc.to_gregorian("萬曆", 35, 3, 3) == d(1607, 3, 30)
    assert dc.to_gregorian("天命", 1, 1, 1) == d(1616, 2, 17)
    assert dc.to_gregorian("天聰", 1, 1, 1) == d(1627, 2, 16)
    assert dc.to_gregorian("崇德", 1, 4, 11) == d(1636, 5, 15)
    assert dc.to_gregorian("萬曆", 44, 1, 1) == dc.to_gregorian("天命", 1, 1, 1) == d(1616, 2, 17)
    assert dc.to_gregorian("萬曆", 48, 7, 1) == dc.to_gregorian("天命", 5, 7, 1) == d(1620, 7, 29)
    assert dc.to_gregorian("天聰", 10, 4, 11) == dc.to_gregorian("崇德", 1, 4, 11) == d(1636, 5, 15)


def test_leap_months():
    # 中研院核对：萬曆35年闰6月15、崇德7年闰11月16（大统历闰十一月）；天命4年无闰正月
    assert dc.to_gregorian("萬曆", 35, 6, 15, leap=False) != d(1607, 8, 7)
    assert dc.to_gregorian("萬曆", 35, 6, 15, leap=True) == d(1607, 8, 7)
    assert dc.to_gregorian("崇德", 7, 11, 16, leap=True) == d(1643, 1, 6)
    with pytest.warns(UserWarning, match="无闰1月"):
        assert dc.to_gregorian("天命四年閏正月甲子") is None


def test_day_number_and_ganzhi():
    # 中研院核对：萬曆40年闰11月15甲戌、崇德元年4月11乙酉
    assert dc.to_gregorian("萬曆", 40, 11, 15, leap=True) == d(1613, 1, 5)
    assert dc.to_gregorian("萬曆", 40, 11, "甲戌", leap=True) == d(1613, 1, 5)
    assert dc.to_gregorian("崇德", 1, 4, 11) == d(1636, 5, 15)
    assert dc.to_gregorian("崇德", 1, 4, "乙酉") == d(1636, 5, 15)


def test_missing_ganzhi_day_returns_none():
    # 中研院核对：萬曆35年3月为小月（甲子初一至壬辰廿九），无癸巳日亦无第30日
    with pytest.warns(UserWarning, match="无癸巳日"):
        assert dc.to_gregorian("萬曆", 35, 3, "癸巳") is None
    with pytest.warns(UserWarning, match="只有29天"):
        assert dc.to_gregorian("萬曆", 35, 3, 30) is None


def test_month_only_returns_bounds():
    # 中研院核对：萬曆35年3月1日 1607-03-28、3月29日 1607-04-25（3月30日报错）
    assert dc.to_gregorian("萬曆", 35, 3, None) == (d(1607, 3, 28), d(1607, 4, 25))


def test_text_parsing_variants():
    # 中研院核对：正体、简体、中文数字、广禄本页眉括号
    assert dc.to_gregorian("萬曆三十五年三月初三") == d(1607, 3, 30)
    assert dc.to_gregorian("万历三十五年三月初三日") == d(1607, 3, 30)
    assert dc.to_gregorian("（萬曆三十五年三月）") == (d(1607, 3, 28), d(1607, 4, 25))
    assert dc.to_gregorian("天聪八年闰八月廿五") == d(1634, 10, 16)
    assert dc.to_gregorian("崇德五年闰正月壬寅") == d(1640, 3, 12)
    assert dc.parse_date("天命四年閏正月甲子") == ("天命", 4, 1, "甲子", True)


def test_ganzhi_year_with_near():
    # 1607 丁未年中研院核对；1667 丁未年据 60 年周期及 lunar_python 换算
    assert dc.to_gregorian("干支", "丁未", 3, 3, near=1607) == d(1607, 3, 30)
    assert dc.to_gregorian("丁未年三月", near=1610) == (d(1607, 3, 28), d(1607, 4, 25))
    assert dc.to_gregorian("干支", "丁未", 1, 1, near=1650) == d(1667, 1, 24)
    with pytest.raises(ValueError, match="near"):
        dc.to_gregorian("丁未年三月")


SINICA_20 = [
    ("萬曆三十五年三月初三", d(1607, 3, 30)),
    ("萬曆三十五年閏六月十五", d(1607, 8, 7)),
    ("萬曆三十七年正月初一", d(1609, 2, 4)),
    ("萬曆四十年閏十一月甲戌", d(1613, 1, 5)),
    ("萬曆四十八年七月初一", d(1620, 7, 29)),
    ("天命元年正月初一", d(1616, 2, 17)),
    ("天命三年閏四月戊辰", d(1618, 6, 2)),
    ("天命四年三月初一", d(1619, 4, 14)),
    ("天命六年三月乙卯", d(1621, 5, 4)),
    ("天命八年閏十月二十", d(1623, 12, 11)),
    ("天命十一年閏六月初八", d(1626, 7, 30)),
    ("天聰元年正月初一", d(1627, 2, 16)),
    ("天聰三年閏四月十二", d(1629, 6, 3)),
    ("天聰五年閏十一月甲辰", d(1631, 12, 27)),
    ("天聰八年閏八月廿五", d(1634, 10, 16)),
    ("天聰九年十二月初一", d(1636, 1, 8)),
    ("崇德元年四月乙酉", d(1636, 5, 15)),
    ("崇德二年閏四月初五", d(1637, 5, 28)),
    ("崇德五年閏正月壬寅", d(1640, 3, 12)),
    ("崇德七年閏十一月十六", d(1643, 1, 6)),
]


@pytest.mark.parametrize("text,expected", SINICA_20)
def test_sinica_20_verified_dates(text, expected):
    assert dc.to_gregorian(text) == expected


def test_chongde_and_tiancong_era_boundary_warns():
    # 崇德元年四月十一（1636-05-15）改元：崇德元年四月十一前与正月到三月越界告警但照算
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("崇德元年正月") == (d(1636, 2, 7), d(1636, 3, 6))
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("崇德元年正月初一") == d(1636, 2, 7)
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("崇德元年四月初十") == d(1636, 5, 14)
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("崇德元年四月甲申") == d(1636, 5, 14)

    # 天聰十年四月十一后与五月以后越界告警但照算
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("天聰十年四月十二") == d(1636, 5, 16)
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("天聰十年四月丙戌") == d(1636, 5, 16)
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("天聰十年五月") == (d(1636, 6, 3), d(1636, 7, 2))

    # 改元当天（四月十一）两个年号均不告警
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert dc.to_gregorian("天聰十年四月十一") == d(1636, 5, 15)
        assert dc.to_gregorian("崇德元年四月十一") == d(1636, 5, 15)
        assert dc.to_gregorian("天命元年正月初一") == d(1616, 2, 17)
        assert dc.to_gregorian("萬曆四十四年正月初一") == d(1616, 2, 17)
    assert caught == []


def test_tiancong_and_chongde_month_four_clipped():
    # 只给到月且跨改元日：天聰十年四月只到初十，崇德元年四月从十一到月底，均不告警
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert dc.to_gregorian("天聰十年四月") == (d(1636, 5, 5), d(1636, 5, 14))
        assert dc.to_gregorian("崇德元年四月") == (d(1636, 5, 15), d(1636, 6, 2))
    assert caught == []


def test_wanli_48_august_onwards_warns():
    # 萬曆四十八年八月起追改泰昌：八月以后越界告警但照算，七月不告警
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert dc.to_gregorian("萬曆四十八年七月") == (d(1620, 7, 29), d(1620, 8, 27))
        assert dc.to_gregorian("萬曆四十八年七月初一") == d(1620, 7, 29)
    assert caught == []

    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("萬曆四十八年八月") == (d(1620, 8, 28), d(1620, 9, 25))
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("萬曆四十八年八月初一") == d(1620, 8, 28)
    with pytest.warns(UserWarning, match="越界"):
        assert dc.to_gregorian("萬曆四十八年九月初一") == d(1620, 9, 26)
