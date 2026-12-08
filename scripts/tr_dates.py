"""白话里的日期后面括号注公历（2026-12-07 制作人要的，做法 Claude 定）。

不改 Hydrogen 的译文（out/ 不动）：算出来的公历另存 run/<册>/dates.jsonl，拼书、出阅读页时由 with_dates() 插进去，
写成"二月二十八日（1621年4月19日）"。

年月怎么定：
  * 年号或干支年和月日连写的（天命六年三月初一日）照写的算，叫"明写"。
  * 其余有年月的册，起始年月取 ce_list.csv 的"dates"（如 天命六年二月至天命七年四月），按页往下走：
    条目开头（页首、○ 后、句号后）的"N月"换月，月份往回走（十二月 → 正月）就进一年；叫"推算"。
    条目开头只有"N日"的用当前的月；文中"N月N日"的，月份比当前大就算上一年。
  * 文中只写"N日"、不带月的不注（可能是"住了十日"这种天数，也可能是别的月）。
  * 闰月那年没有、干支日那个月没有、条目日子往回走却没写换月的，都不注，列进报告。
  * 洪字、藏字、往字、宿字、露字、致字、無號（无年月）和宙字、荒字、昃字（年月紊乱，荒字、昃字广禄本只各有一个年月记号）只注"明写"的。
  * 条目开头单写的年（戊午年、黃猴年、天命六年）在这一册的年份范围里就换年。颜色加生肖的年照阴阳配成干支。
后金用大统历，和换算库个别月份可能差一天，见 v2_1.md 10.8 第 2 条。

用法：python scripts/tr_dates.py        出各册 dates.jsonl、run/dates_report.md、run/dates_review.html
"""
import csv
import html
import json
import random
import re
import sys
import warnings
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import date_conv as dc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "05_translation" / "run"
SHOW = {"huang": "荒字", "ze": "昃字"}
NODATE = {"洪字", "藏字", "往字", "宿字", "露字", "致字", "無號", "宙字", "荒字", "昃字"}
ERA_BASE = {"萬曆": 1572, "天命": 1615, "天聰": 1626, "崇德": 1635}
NUM = r"[元正一二三四五六七八九十廿]+"
DAY = r"(?:初[一二三四五六七八九十]|二十[一二三四五六七八九]?|三十|十[一二三四五六七八九]?|[一二三四五六七八九])"
GZ = r"[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]"
COLOR = {"青": 0, "綠": 0, "藍": 0, "紅": 2, "赤": 2, "黃": 4, "白": 6, "黑": 8}
ANIMAL = "鼠牛虎兔龍蛇馬羊猴雞狗豬"
YEAR = rf"(?:萬曆|天命|天聰|崇德){NUM}年|{GZ}年|[{''.join(COLOR)}][{ANIMAL}]年"
# 注文（原檔塗去……）〔……〕先抹成等长的＿，位置不变，月日中间夹着注文也认得
NOTE = re.compile(r"（[^（）]{0,30}）|〔[^〔〕]{0,40}〕")
PAT = re.compile(rf"(?:(?P<y>{YEAR})＿*)?(?:(?P<lp>閏)?＿*(?P<mon>正|十[一二]?|[一二三四五六七八九])?＿*(?P<yue>月)＿*)?"
                 rf"(?:(?P<d>{DAY})日|(?P<gz>{GZ})日)?")
HEAD = re.compile(r"(^|○\s*|[。」！\n]\s*)$")


def lunar_year(txt, near):
    m = re.match(rf"(萬曆|天命|天聰|崇德)({NUM})年", txt)
    if m:
        n = dc._parse_num(m[2])
        return ERA_BASE[m[1]] + n if 1 <= n <= dc.ERA_SPAN[m[1]][1] else None  # 萬曆五十七年这种没有的年，不注
    if txt[0] in COLOR:  # 顏色定天干的阴阳两个、生肖定地支，奇偶对上的那个
        br = ANIMAL.index(txt[1])
        gz = dc.GANZHI[next(i for i in range(60) if i % 12 == br and i % 10 in (COLOR[txt[0]], COLOR[txt[0]] + 1))]
    else:
        gz = txt[:2]
    if gz not in dc.GANZHI_IDX:
        return None  # 译文写错的干支（戊未），不注
    diff = (dc.GANZHI_IDX[gz] - (near - 4)) % 60
    return near + (diff - 60 if diff > 1 else diff)  # 干支年多是追述往年：取当前年往前最近的那个，最多往后一年


def step(mo, leap, mm, ll):
    """条目开头换月：同月、本月的闰月、往后一两个月（十二月 → 正月 进一年）算换月，返回进几年；往回走、跳太远的返回 None"""
    if (mm, ll) == (mo, leap) or (mm == mo and ll and not leap):
        return 0
    d = (mm - mo) % 12
    return (1 if mm < mo else 0) if 1 <= d <= 2 else None


def greg(y, mo, day, leap):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            r = dc.to_gregorian("干支", dc.GANZHI[(y - 4) % 60], mo, day, leap, near=y)
        except ValueError:
            return None
    return r if r and not isinstance(r, tuple) else None


def book_range(txt):
    """ce_list 的 dates → ((起始农历年, 月), (末年, 月))；没有年号的返回 None。只写年没写月的年按一到十二月算"""
    pts, era, y = [], None, None
    for m in re.finditer(rf"(萬曆|天命|天聰|崇德)?({NUM})年|(閏)?({NUM})月", txt):
        if m[2]:
            era = m[1] or era
            if not era:
                continue
            if y is not None and not any(p[0] == y for p in pts):
                pts += [(y, 1), (y, 12)]
            y = ERA_BASE[era] + dc._parse_num(m[2])
        elif y is not None:
            pts.append((y, dc._parse_num(m[4])))
    if y is not None and not any(p[0] == y for p in pts):
        pts += [(y, 1), (y, 12)]
    return (min(pts), max(pts)) if pts else None


def books():
    rows = list(csv.DictReader(open(ROOT / "01_data_prep" / "ce_list.csv", encoding="utf-8")))
    dates = {r["ce"]: r["dates"] for r in rows}
    return [(b, SHOW.get(b, b), dates[SHOW.get(b, b)]) for b in ["huang", "ze"] + [r["ce"] for r in rows if r["ce"] not in ("荒字", "昃字")]]


def run_book(b, name, dtxt):
    rng = None if name in NODATE else book_range(dtxt)
    (y, mo), leap, lastday = (rng[0] if rng else (None, None)), False, 0
    seen = False  # 这一册白话里写出过月份没有；没写出过之前，只有"N日"的不注（餘字起头按册表当七月，其实不是）

    def inr(yy, mm):
        return rng is not None and rng[0] <= (yy, mm) <= rng[1]

    res, bad = [], []
    for f in sorted((RUN / b / "out").glob("*.json")):
        key = f.stem
        bh = str(json.loads(f.read_text(encoding="utf-8")).get("baihua", ""))
        mk = NOTE.sub(lambda m: "＿" * len(m[0]), bh)
        for m in PAT.finditer(mk):
            if not m[0] or not (m["d"] or m["gz"] or (m["yue"] and (m["mon"] or m["lp"]))):
                continue
            head = bool(HEAD.search(mk[max(0, m.start() - 3):m.start()]))
            hasmon = bool(m["yue"] and (m["mon"] or m["lp"]))
            day = dc._parse_num(m["d"]) if m["d"] else m["gz"]
            e = {"key": key, "end": m.end(), "text": bh[m.start():m.end()]}
            if m["y"]:
                yy = lunar_year(m["y"], y or 1620)
                if yy is None:
                    bad.append({**e, "why": "年份不成立（干支不成对，或年号没有这一年）"})
                    continue
                mm = dc._parse_num(m["mon"]) if hasmon and m["mon"] else None
                if head and rng and rng[0][0] <= yy <= rng[1][0]:
                    y, mo, leap, lastday = yy, mm, bool(m["lp"]), (day if isinstance(day, int) else 0)
                    seen = seen or mm is not None
                if mm is None or not day:
                    continue
                ll, basis = bool(m["lp"]), "明写"
            elif y is None:
                continue
            elif hasmon:
                if m["mon"]:
                    mm, ll = dc._parse_num(m["mon"]), bool(m["lp"])
                elif mo:
                    mm, ll = mo, True  # 「閏月」：当前这个月的闰月
                else:
                    continue
                if head:
                    # 换月要往前走一两个月以内（二月 → 十月、三月 → 二月 多半是追述），还要在这一册的年月范围里
                    k = 0 if mo is None else step(mo, leap, mm, ll)
                    yy = y + (k or 0)
                    if mo is None and not inr(yy, mm) and inr(yy + 1, mm):
                        yy += 1
                    head = k is not None and inr(yy, mm)
                if head:
                    y, mo, leap, lastday, seen = yy, mm, ll, (day if isinstance(day, int) else 0), True
                    if not day:
                        continue
                    basis = "推算"
                else:
                    if not day:
                        continue
                    yy, basis = (y - 1 if mo and (mm, ll) > (mo, leap) else y), "推算"
                    if not inr(yy, mm):
                        bad.append({**e, "why": "文中追述的日子，不在这一册的年月里，年份定不了"})
                        continue
            elif head and mo and seen:
                yy, mm, ll, basis = y, mo, leap, "推算"
                if isinstance(day, int):
                    if day < lastday:
                        bad.append({**e, "why": f"日子从 {lastday} 往回走到 {day}，没写换月（到下一个写了月的地方之前都不注）"})
                        mo = None
                        continue
                    lastday = day
            else:
                continue
            g = greg(yy, mm, day, ll)
            if g is None:
                bad.append({**e, "why": f"农历 {yy} 年{'閏' if ll else ''}{mm}月没有这一天（{day}）"})
                continue
            res.append({**e, "greg": f"{g.year}年{g.month}月{g.day}日", "basis": basis,
                        "lunar": f"{yy}-{'閏' if ll else ''}{mm}-{day}"})
    with open(RUN / b / "dates.jsonl", "w", encoding="utf-8") as fo:
        for r in res:
            fo.write(json.dumps(r, ensure_ascii=False) + chr(10))
    return res, bad


def with_dates(bh, entries):
    """把 dates.jsonl 里这一页的公历插进白话"""
    for e in sorted(entries, key=lambda e: -e["end"]):
        bh = bh[:e["end"]] + f"（{e['greg']}）" + bh[e["end"]:]
    return bh


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    rep = ["# 白话日期注公历（tr_dates.py 出）", "", "| 册 | 注了几处 | 明写 | 推算 | 没注、要人看 |", "| :-- | --: | --: | --: | --: |"]
    allbad, review = [], []
    rnd = random.Random(7)
    tot = Counter()
    for b, name, dtxt in books():
        if not (RUN / b / "out").exists():
            continue
        res, bad = run_book(b, name, dtxt)
        c = Counter(r["basis"] for r in res)
        tot.update(c)
        tot["没注"] += len(bad)
        rep.append(f"| {name} | {len(res)} | {c['明写']} | {c['推算']} | {len(bad)} |")
        allbad += [(name, x) for x in bad]
        bykey = {}
        for r in res:
            bykey.setdefault(r["key"], []).append(r)
        for k in rnd.sample(sorted(bykey), min(3, len(bykey))):
            bh = str(json.loads((RUN / b / "out" / f"{k}.json").read_text(encoding="utf-8")).get("baihua", ""))
            review.append((name, k, dtxt, bh, bykey[k]))
    rep += ["", f"合计注 {sum(tot[k] for k in ('明写', '推算'))} 处（明写 {tot['明写']}、推算 {tot['推算']}），没注 {tot['没注']} 处。", "",
            "## 没注的（要人看）", ""] + [f"* {n} {x['key']}「{x['text']}」：{x['why']}" for n, x in allbad]
    (RUN / "dates_report.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    page = ["<!doctype html><meta charset='utf-8'><title>日期注公历抽查</title><style>body{font:15px/1.8 'Microsoft YaHei';margin:20px 40px;background:#fbfaf7}"
            "h3{margin:22px 0 4px;font-size:15px}.d{color:#777;font-size:13px}ins{color:#b0381e;text-decoration:none;font-weight:bold}</style>",
            "<h2>日期注公历抽查（每册随机 3 页；红字是脚本加的公历）</h2><p class='d'>核对办法：挑几条去中研院\"两千年中西历转换\"网站，把年号、月、日填进去，看公历对不对。灰字是这一册的年代。</p>"]
    for name, k, dtxt, bh, es in review:
        s = html.escape(with_dates(bh, es)).replace("（", "\x00")
        for e in es:
            s = s.replace(f"\x00{e['greg']}）", f"<ins>（{e['greg']}）</ins>", 1)
        page.append(f"<h3>{name} {k}</h3><div class='d'>{html.escape(dtxt)}；本页依据："
                    + "、".join(f"{e['text']}→农历 {e['lunar']}（{e['basis']}）" for e in es) + f"</div><p>{s.replace(chr(0), '（')}</p>")
    (RUN / "dates_review.html").write_text("\n".join(page), encoding="utf-8")
    print("\n".join(rep[:4 + len(books())]))
    print(rep[-len(allbad) - 4] if allbad else "")


if __name__ == "__main__":
    main()
