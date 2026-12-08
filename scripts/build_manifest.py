"""建全书台账 01_data_prep/manifest.csv：1969 版第 1–5378 页每页一行。

依据：vol_pages.csv（《述略》给的各册页码范围）、page_segments.csv（PDF 页和书上页码的对照）、
ce_ranges.csv（第 1 册里荒字、昃字的分界）、scan_vXX.csv（jmzd_pages.py scan 算出的空白页、手指、中缝）。
PDF 里没有页码的插页、重拍的对页不进台账，记在 pdf_skip.csv。
看图改过的空白判定、中缝、正文框在 page_fixes.csv（切图脚本也读它），改了哪种写进 note。
用法：uv run python scripts/build_manifest.py
"""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREP = ROOT / "01_data_prep"


def load_segments(path=PREP / "page_segments.csv"):
    return [dict(r, vol=int(r["vol"]), pdf_from=int(r["pdf_from"]), pdf_to=int(r["pdf_to"]), k=int(r["k"]))
            for r in csv.DictReader(open(path, encoding="utf-8"))]


def book_page(segments, vol: int, pdf_page: int, side: str):
    """PDF 页 + 左右 → 书上页码；不在登记范围里、或算出来小于 1 的返回 None。side 为 'S' 是单页扫描（第 10 册）。"""
    for s in segments:
        if s["vol"] == vol and s["pdf_from"] <= pdf_page <= s["pdf_to"]:
            n = pdf_page + s["k"] if side == "S" else 2 * pdf_page + s["k"] + (1 if side == "R" else 0)
            return n if n >= 1 else None
    return None


def load_ce(path=PREP / "ce_ranges.csv"):
    return [(r["ce"], int(r["page_from"]), int(r["page_to"])) for r in csv.DictReader(open(path, encoding="utf-8"))]


def ce_of(ce_ranges, page: int):
    for name, a, b in ce_ranges:
        if a <= page <= b:
            return name
    return ""


def load_vols(path=PREP / "vol_pages.csv"):
    return {int(r["vol"]): (int(r["page_from"]), int(r["page_to"]), r["ce"].split())
            for r in csv.DictReader(open(path, encoding="utf-8"))}


def vol_of(vols, page: int):
    for v, (a, b, _) in vols.items():
        if a <= page <= b:
            return v
    return None


def load_ce_bounds(vols, path=PREP / "ce_bounds.csv"):
    """合装各册的分界（看图定的，见 ce_bounds.csv 的 evidence）。每本里各段必须首尾相接、正好铺满这本的页码范围。"""
    if not path.exists():
        return []
    rows = [(int(r["vol"]), r["ce"], int(r["page_from"]), int(r["page_to"]), r["sure"])
            for r in csv.DictReader(open(path, encoding="utf-8"))]
    for v in {r[0] for r in rows}:
        seg = sorted((a, b) for vv, _, a, b, _ in rows if vv == v)
        a, b, _ = vols[v]
        ok = seg[0][0] == a and seg[-1][1] == b and all(x[1] + 1 == y[0] for x, y in zip(seg, seg[1:]))
        if not ok:
            raise SystemExit(f"ce_bounds.csv 第 {v} 册的段没有首尾相接铺满 {a}-{b}：{seg}")
    return rows


def build():
    segs, ces, vols = load_segments(), load_ce(), load_vols()
    bounds = load_ce_bounds(vols)
    from jmzd_pages import load_fixes
    fixes = load_fixes()
    rows = {}
    for vol in sorted({s["vol"] for s in segs}):
        a, b, _ = vols[vol]
        for r in csv.DictReader(open(PREP / f"scan_v{vol:02d}.csv", encoding="utf-8")):
            p = int(r["pdf_page"])
            n = book_page(segs, vol, p, r["side"])
            if n is None or not a <= n <= b:  # 第一张右页前面的左页、最后一张左页后面的右页不是本册正文
                continue
            rows[n] = {
                "page_1969": n, "vol": vol, "pdf_page": p, "side": r["side"],
                "file": f"pages_clean/v{vol:02d}/v{vol:02d}_p{p:04d}{r['side']}.png",
                "ce": ce_of(ces, n), "blank": r["blank"], "ink": r["ink"],
                "finger_px": r["finger_px"], "gutter_x": r["gutter_x"],
                "crop_box": r["crop_box"], "finger_in_text": r["finger_in_text"], "ink_cut": r["ink_cut"], "note": "",
            }
    for (n, kind), v in fixes.items():
        if kind == "blank" and n in rows:
            rows[n]["blank"], rows[n]["note"] = v, "看图定：没有满文" if v == "1" else "看图定：有满文"
    lo, hi = 1, max(b for _, b, _ in vols.values())
    done = {s["vol"] for s in segs}
    for n in range(lo, hi + 1):
        v = vol_of(vols, n)
        if n in rows:
            r = rows[n]
        else:
            r = rows[n] = {"page_1969": n, "vol": v, "pdf_page": "", "side": "", "file": "", "ce": ce_of(ces, n),
                           "blank": "", "ink": "", "finger_px": "", "gutter_x": "", "crop_box": "",
                           "finger_in_text": "", "ink_cut": "", "note": "PDF 缺页" if v in done else "这一册还没切"}
        if not r["ce"]:  # 一册只装一册原档的直接填；装几册的按 ce_bounds.csv 填，拿不准的在 note 里标
            if len(vols[v][2]) == 1:
                r["ce"] = vols[v][2][0]
            for _, ce, a, b, sure in bounds:
                if a <= n <= b:
                    r["ce"] = ce
                    if sure != "是":
                        r["note"] = (r["note"] + "；" if r["note"] else "") + "分册界拿不准"
    out = PREP / "manifest.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[lo].keys()))
        w.writeheader()
        for n in sorted(rows):
            w.writerow(rows[n])
    print("wrote", out, "pages", lo, "-", hi, "rows", len(rows))
    return rows


if __name__ == "__main__":
    build()
