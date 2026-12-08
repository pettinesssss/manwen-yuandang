"""原档年号/干支纪年日期换算为公历日期（v2_1.md 10.8 第 2 条）。"""
import datetime
import re
import warnings

from lunar_python import Lunar, LunarMonth

ERA_SPAN = {"萬曆": (1572, 48), "天命": (1615, 11), "天聰": (1626, 10), "崇德": (1635, 8)}
ERA_NORM = {"万历": "萬曆", "萬歷": "萬曆", "万曆": "萬曆", "天聪": "天聰"}

STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"
GANZHI = [STEMS[i % 10] + BRANCHES[i % 12] for i in range(60)]
GANZHI_IDX = {gz: i for i, gz in enumerate(GANZHI)}
CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

DATE_RE = re.compile(
    r"^(?:(萬曆|天命|天聰|崇德)([元一二三四五六七八九十\d]+)年|([甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥])年)"
    r"(閏)?([正元一二三四五六七八九十\d]+)月"
    r"(?:([甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]|[初一二三四五六七八九十廿卅\d]+?)日?)?$"
)


def _parse_num(s: str) -> int:
    """解析中文或阿拉伯数字（支持 元/正/初/廿/卅/十）。"""
    if s.isdigit():
        return int(s)
    if s in ("元", "正"):
        return 1
    s = s.removeprefix("初")
    if s == "廿":
        return 20
    if s == "卅":
        return 30
    if len(s) == 2 and s[0] in ("廿", "卅") and s[1] in CN_DIGITS:
        return (20 if s[0] == "廿" else 30) + CN_DIGITS[s[1]]
    if "十" in s:
        hi, _, lo = s.partition("十")
        tens = CN_DIGITS[hi] if hi in CN_DIGITS else (1 if hi == "" else -1)
        ones = CN_DIGITS[lo] if lo in CN_DIGITS else (0 if lo == "" else -1)
        if tens >= 0 and ones >= 0:
            return tens * 10 + ones
    if s in CN_DIGITS:
        return CN_DIGITS[s]
    raise ValueError(f"无法解析数字: {s!r}")


def parse_date(text: str) -> tuple[str, int | str, int, int | str | None, bool]:
    """解析原档/页眉日期文字，返回 (era, year, month, day, leap)。"""
    cleaned = text.strip().strip("()（）").replace("闰", "閏")
    for k, v in ERA_NORM.items():
        cleaned = cleaned.replace(k, v)
    m = DATE_RE.match(cleaned)
    if not m:
        raise ValueError(f"无法解析日期文字: {text!r}")
    era_name, era_yr, gz_yr, leap_mark, mo, day_s = m.groups()
    if era_name:
        era, year = era_name, _parse_num(era_yr)
    else:
        era, year = "干支", gz_yr
    month = _parse_num(mo)
    if day_s is None:
        day = None
    elif day_s in GANZHI_IDX:
        day = day_s
    else:
        day = _parse_num(day_s)
    return era, year, month, day, bool(leap_mark)


def _solar(lunar_year: int, month_arg: int, day_num: int) -> datetime.date:
    s = Lunar.fromYmd(lunar_year, month_arg, day_num).getSolar()
    return datetime.date(s.getYear(), s.getMonth(), s.getDay())


# 崇德改元据《清太宗实录》卷二十八；萬曆四十八年八月追改泰昌据《明光宗实录》卷三
def _check_era_bounds(era: str, year: int, month: int, day_num: int | None, count: int) -> tuple[int, int]:
    """核对改元边界：越界发警告但照算；跨改元日的月份按改元日截开首尾日。"""
    if era == "崇德" and year == 1:
        if day_num is None and month == 4:
            return 11, count
        if month < 4 or (day_num is not None and (month, day_num) < (4, 11)):
            warnings.warn("越界：崇德这一天尚未改元，原档可能追用新称，要人看", stacklevel=3)
    elif era == "天聰" and year == 10:
        if day_num is None and month == 4:
            return 1, 10
        if month > 4 or (day_num is not None and (month, day_num) > (4, 11)):
            warnings.warn("越界：天聰这一天已经改元，原档可能沿用旧称，要人看", stacklevel=3)
    elif era == "萬曆" and year == 48 and month >= 8:
        warnings.warn("越界：萬曆这一天已经改元，原档可能沿用旧称，要人看", stacklevel=3)
    return 1, count


def to_gregorian(
    era: str,
    year: int | str | None = None,
    month: int | None = None,
    day: int | str | None = None,
    leap: bool = False,
    near: int | None = None,
) -> datetime.date | tuple[datetime.date, datetime.date] | None:
    """将年号/干支纪年农历日期（或文字日期）换算为公历日期；只给到月时返回首尾两天。"""
    if year is None:
        era, year, month, day, leap = parse_date(era)

    era = ERA_NORM.get(era, era)
    if era == "干支":
        if near is None:
            raise ValueError("干支纪年需要提供参照公历年 near")
        if year not in GANZHI_IDX:
            raise ValueError(f"未知干支: {year!r}")
        diff = (GANZHI_IDX[year] - (near - 4)) % 60
        if diff > 30:
            diff -= 60
        lunar_year = near + diff
    else:
        if era not in ERA_SPAN:
            raise ValueError(f"未知年号: {era!r}")
        base, max_y = ERA_SPAN[era]
        if not (1 <= year <= max_y):
            raise ValueError(f"{era}年数超出范围 1..{max_y}: {year}")
        lunar_year = base + year

    if not (1 <= month <= 12):
        raise ValueError(f"月份超出范围 1..12: {month}")

    m_arg = -month if leap else month
    lm = LunarMonth.fromYm(lunar_year, m_arg)
    if lm is None:
        warnings.warn(f"农历{lunar_year}年无闰{month}月", stacklevel=2)
        return None
    count = lm.getDayCount()

    if day is None:
        start_d, end_d = _check_era_bounds(era, year, month, None, count)
        return (_solar(lunar_year, m_arg, start_d), _solar(lunar_year, m_arg, end_d))

    if isinstance(day, int):
        if not (1 <= day <= 30):
            raise ValueError(f"日数超出范围 1..30: {day}")
        if day > count:
            warnings.warn(f"农历{lunar_year}年{'闰' if leap else ''}{month}月只有{count}天，无第{day}日", stacklevel=2)
            return None
        day_num = day
    else:
        if day not in GANZHI_IDX:
            raise ValueError(f"未知日干支: {day!r}")
        d1_gz = Lunar.fromYmd(lunar_year, m_arg, 1).getDayInGanZhi()
        day_num = 1 + (GANZHI_IDX[day] - GANZHI_IDX[d1_gz]) % 60
        if day_num > count:
            last_gz = GANZHI[(GANZHI_IDX[d1_gz] + count - 1) % 60]
            warnings.warn(
                f"农历{lunar_year}年{'闰' if leap else ''}{month}月（初一{d1_gz}至第{count}日{last_gz}）无{day}日",
                stacklevel=2,
            )
            return None
    _check_era_bounds(era, year, month, day_num, count)
    return _solar(lunar_year, m_arg, day_num)
