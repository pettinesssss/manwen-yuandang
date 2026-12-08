"""1969 台北版《旧满洲档》翻拍 PDF 的切页、校色、空白页和手指检测。

用法：
  uv run python scripts/jmzd_pages.py scan  <册号> [起始PDF页 结束PDF页]   # 只算统计，写 01_data_prep/scan_v<册号>.csv
  uv run python scripts/jmzd_pages.py export <册号> <起始PDF页> <结束PDF页>  # 输出单页图到 01_data_prep/pages_clean/v<册号>/
"""
import csv
import sys
from pathlib import Path

import cv2
import pymupdf as fitz
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "00_raw_sources"
PREP = ROOT / "01_data_prep"

OUT_SCALE = 0.85          # 统一缩放比例：整页约 1300 像素宽 → 约 1100（v2.1 第 1 步）；裁过的图按同一比例，字的大小全书一致
OUT_SCALE_SINGLE = 0.50   # 第 10 册扫描单页：纸高约 3000 像素，前 9 册对页里纸高约 1780，0.85 × 1780/3000 ≈ 0.50（Claude 定，2026-12-01 量了几页）
CROP_MARGIN = 0.02        # 正文框外留的边（按整页长边算）
CROP_MARGIN_BOTTOM = 0.005  # 下边只留一点：正文下面就是页码和手指（竖向连字时框已经往下多出约 20 像素）
COL_GAP = 0.06            # 字列之间的空隙小于页宽 6% 的算同一串（列距实测约 4%–5%）
KEEP_COL = 0.05           # 一串字列的墨迹量不到最多那串的 5% 就不算（零星墨点）
KEEP_ROW = 0.015          # 一串行的墨迹量不到最多那串的 1.5% 就不算：页码约 0.6%，单独一个尾词约 3%
ROW_GAP = 0.025           # 上下空白小于页高 2.5% 的算同一串；页码离正文底边实测约 3%（第 60 页左 56 像素）
GUTTER_BAND = (0.40, 0.60)
BLANK_INK = 0.004         # 正文区黑字像素占比低于这个算空白页（按第 1 册抽样定，见 scan 输出）


def volume_pdf(vol: int) -> Path:
    return RAW / f"旧满洲档（第{vol:02d}册）.pdf"


def load_spread(doc: fitz.Document, pno: int) -> np.ndarray:
    """取 PDF 第 pno 页（从 1 数）里嵌着的原图，返回 BGR。"""
    page = doc[pno - 1]
    xref = page.get_images()[0][0]
    raw = doc.extract_image(xref)["image"]
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def finger_mask(bgr: np.ndarray) -> np.ndarray:
    """压书手指：偏红、饱和度高、不太暗的大块，且必须连到图的下边沿（手指从下面伸进来）。
    墨迹在黄光下也偏红，但很暗、很细，靠亮度下限和"连到下边沿"排除。返回 uint8 掩码（255=手指）。"""
    h = bgr.shape[0]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    red = ((hue <= 10) | (hue >= 160)) & (sat >= 60) & (val >= 90)   # 别放宽：白光下偏紫的粗笔画会被认成手指（第 6 页踩过）
    m = red.astype(np.uint8) * 255
    m[: int(h * 0.65)] = 0
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m)
    keep = np.zeros_like(m)
    for i in range(1, n):
        x, y, ww, hh, area = stats[i]
        if area >= 6000 and y + hh >= h - 3:
            keep[lab == i] = 255
    # 不看颜色的第二道：比纸面暗得多的粗大实心块（开运算先把细笔画抹掉），连到下边沿的 → 手指或书下面的桌布。
    # 白光下手指偏灰，上面按颜色认不出来，靠这一道；字离下边沿总隔着页边和页码，不会被认进来。
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    paper = float(np.percentile(gray[int(h * 0.2): int(h * 0.7)], 90))
    dark = (gray < paper * 0.62).astype(np.uint8)   # 白光手指约为纸面亮度的 57%；中缝阴影淡得多，0.75 时会被认进来（第 6 页）
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((17, 17), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(dark)
    for i in range(1, n):
        x, y, ww, hh, area = stats[i]
        if area >= 6000 and y + hh >= h - 3 and y > h * 0.6:
            keep[lab == i] = 255
    return cv2.dilate(keep, np.ones((31, 31), np.uint8))


def flatten(bgr: np.ndarray) -> np.ndarray:
    """去灯光偏色和光照不均：每个通道除以估出来的纸面亮度，再转灰度。墨色浓淡保留。"""
    small = cv2.resize(bgr, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    bg = cv2.morphologyEx(small, cv2.MORPH_CLOSE, np.ones((31, 31), np.uint8))
    bg = cv2.GaussianBlur(bg, (0, 0), 15)
    bg = cv2.resize(bg, (bgr.shape[1], bgr.shape[0]), interpolation=cv2.INTER_LINEAR)
    norm = bgr.astype(np.float32) / np.maximum(bg.astype(np.float32), 1.0)
    gray = cv2.cvtColor(np.clip(norm * 255.0, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)
    return gray


def find_gutter(gray: np.ndarray, raw_gray: np.ndarray) -> int:
    """中缝：两页正文之间没有字的那段空白里，最暗的折痕。
    先在 GUTTER_BAND 范围里找"竖向几乎没墨"的最长一段，再在这段里找原图最暗的竖线；
    这段空白找不到时（两页字挤到中缝），退回到范围内最暗的竖线。"""
    h, w = gray.shape
    rows = slice(int(h * 0.10), int(h * 0.85))
    col_ink = (gray[rows] < 110).mean(axis=0)
    col_ink = np.convolve(col_ink, np.ones(15) / 15, mode="same")
    shade = np.convolve(raw_gray[rows].astype(np.float32).mean(axis=0), np.ones(9) / 9, mode="same")
    lo, hi = int(w * GUTTER_BAND[0]), int(w * GUTTER_BAND[1])
    empty = col_ink[lo:hi] < 0.003
    best, run_start, best_len = None, None, 0
    for i, e in enumerate(np.append(empty, False)):
        if e and run_start is None:
            run_start = i
        elif not e and run_start is not None:
            if i - run_start > best_len:
                best, best_len = (run_start, i), i - run_start
            run_start = None
    if best is None or best_len < w * 0.01:
        return lo + int(np.argmin(shade[lo:hi]))
    a, b = lo + best[0], lo + best[1]
    return a + int(np.argmin(shade[a:b]))


def ink_ratio(gray: np.ndarray, mask: np.ndarray | None = None) -> float:
    """正文区（去掉四周 8% 和手指）里的黑字像素占比。"""
    h, w = gray.shape
    y0, y1, x0, x1 = int(h * 0.08), int(h * 0.85), int(w * 0.08), int(w * 0.92)
    g = gray[y0:y1, x0:x1]
    ink = g < 110
    if mask is not None:
        ink &= mask[y0:y1, x0:x1] == 0
    return float(ink.mean())


def single_gutter(raw_gray: np.ndarray, neighbor: str):
    """第 10 册的单页扫描会照进隔壁页的一条边。neighbor 是隔壁在哪边（'R'/'L'），返回中缝直线 (半高处的 x, 斜率)。
    中缝是从上到下连着的一条暗线；字列中间有空白，所以按"整列里偏亮的那四分之一"比，字列仍然是白的，只有中缝是暗的。
    书放得有点歪，逐个斜率试，取最暗的。范围按全册 776 页量的（Claude 定，2026-12-03）。"""
    f = 0.25
    s = cv2.resize(raw_gray, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    h, w = s.shape
    x0, x1 = (int(w * 0.775), int(w * 0.915)) if neighbor == "R" else (int(w * 0.01), int(w * 0.17))
    best = (-1.0, 0, 0.0)
    for k in np.arange(-0.032, 0.0321, 0.004):
        t = cv2.warpAffine(s, np.float32([[1, -k, k * h / 2], [0, 1, 0]]), (w, h), borderMode=cv2.BORDER_REPLICATE)
        p = np.percentile(t[int(h * 0.2): int(h * 0.93)], 75, axis=0)
        for x in range(x0, x1):
            d = min(p[max(0, x - 30): x + 1].max(), p[x: x + 31].max()) - p[x]
            if d > best[0]:
                best = (float(d), x, float(k))
    return best[1] / f, best[2]


def drop_neighbor(gray: np.ndarray, gutter, neighbor: str, pad: int = 12) -> np.ndarray:
    """中缝连同隔壁页盖成白的，图的大小和坐标不变。"""
    x, k = gutter
    h, w = gray.shape
    line = (x + k * (np.arange(h) - h / 2))[:, None]
    cols = np.arange(w)[None, :]
    out = gray.copy()
    out[cols >= line - pad if neighbor == "R" else cols <= line + pad] = 255
    return out


def neighbor_side(vol: int, pdf_page: int) -> str:
    """单页扫描的隔壁页在哪边：书上双数页在左、隔壁在右，单数页反过来。没有书上页码的插页返回空。"""
    n = _book_page(vol, pdf_page, "S")
    return "" if n is None else "R" if n % 2 == 0 else "L"


_SEG, _FIX = None, None


def _book_page(vol: int, pdf_page: int, side: str):
    global _SEG
    from build_manifest import book_page, load_segments
    _SEG = _SEG or load_segments()
    return book_page(_SEG, vol, pdf_page, side)


def load_fixes(path=PREP / "page_fixes.csv"):
    """看图定的修正：{(页码, 种类): 值}。种类 gutter 是对页中缝的 x（记在左页），box 是正文框，blank 是改空白判定（1 没有满文、0 有满文）。"""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {(int(r["page_1969"]), r["kind"]): r["value"] for r in csv.DictReader(f)}


def fix_of(vol: int, pdf_page: int, side: str, kind: str):
    global _FIX
    _FIX = load_fixes() if _FIX is None else _FIX
    v = _FIX.get((_book_page(vol, pdf_page, side), kind))
    return None if v is None else [int(x) for x in v.split(",")]


def pages_of(doc, vol: int, pdf_page: int):
    """一张 PDF 页切成的各面，修正表已经用上：[(side, 灰度单页, 手指掩码, 中缝, 指定的正文框或 None)]。"""
    g = fix_of(vol, pdf_page, "L", "gutter")
    return [(side, gray, fm, gx, fix_of(vol, pdf_page, side, "box"))
            for side, gray, fm, gx in split_spread(load_spread(doc, pdf_page), neighbor_side(vol, pdf_page), g and g[0])]


def split_spread(bgr: np.ndarray, neighbor: str = "", gutter: int | None = None):
    """返回 [(side, 灰度单页, 手指掩码, 中缝)]，side 为 'L'/'R'；竖的图是第 10 册的扫描单页，side 为 'S'，没有手指，
    neighbor 写明隔壁页在哪边时把隔壁盖白；gutter 是指定的对页中缝，不给就自己找。"""
    gray = flatten(bgr)
    if bgr.shape[0] > bgr.shape[1]:
        gx = 0
        if neighbor:
            g = single_gutter(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), neighbor)
            gray, gx = drop_neighbor(gray, g, neighbor), int(g[0])
        return [("S", gray, np.zeros_like(gray), gx)]
    fm = finger_mask(bgr)
    gx = gutter or find_gutter(gray, cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
    out = []
    for side, sl in (("L", slice(0, gx)), ("R", slice(gx, gray.shape[1]))):
        out.append((side, gray[:, sl], fm[:, sl], gx))
    return out


def _clean_ink(gray: np.ndarray, fm: np.ndarray) -> np.ndarray:
    """墨迹图，去掉不是字的东西（只用来算正文框，不改输出图）：很长的直线（书口、页边）、实心大块（手指、阴影）。"""
    h, w = gray.shape
    raw = ((gray < 110) & (fm == 0)).astype(np.uint8)
    lines = cv2.morphologyEx(raw, cv2.MORPH_OPEN, np.ones((int(h * 0.25), 1), np.uint8))
    lines |= cv2.morphologyEx(raw, cv2.MORPH_OPEN, np.ones((1, int(w * 0.25)), np.uint8))
    blobs = cv2.morphologyEx(raw, cv2.MORPH_OPEN, np.ones((21, 21), np.uint8))
    blobs = cv2.dilate(blobs, np.ones((31, 31), np.uint8))   # 手指边缘留下的轮廓也一起去掉
    raw = raw & (cv2.dilate(lines, np.ones((7, 7), np.uint8)) == 0) & (blobs == 0)
    n, lab, st, _ = cv2.connectedComponentsWithStats(raw)
    # 宽过页宽 12% 的墨块不是满文（白光下深浅不匀的手指、阴影）；不到 30 像素的是纸面噪点，会把正文和页码连成一段
    drop = [i for i in range(1, n) if st[i, 2] > w * 0.12 or st[i, 4] < 30]
    if drop:
        raw = raw & ~np.isin(lab, drop)
    return _drop_page_number(raw)


def _drop_page_number(raw: np.ndarray) -> np.ndarray:
    """印刷页码（如「— 17 —」）：下部 30% 里，三个以上又矮又小的字块排在同一水平线上、总宽不到页宽 20%。
    满文字块是竖着长的，不会这样横排。找到就从墨迹图里抹掉。"""
    h, w = raw.shape
    n, lab, st, cen = cv2.connectedComponentsWithStats(raw)
    small = [i for i in range(1, n) if st[i, 1] > h * 0.70 and st[i, 3] < h * 0.02 and st[i, 2] < w * 0.06
             and st[i, 4] >= 8]
    small.sort(key=lambda i: cen[i, 1])
    out = raw.copy()
    k = 0
    while k < len(small):
        grp = [small[k]]
        while k + 1 < len(small) and cen[small[k + 1], 1] - cen[grp[0], 1] < h * 0.008:
            k += 1
            grp.append(small[k])
        xs0 = min(st[i, 0] for i in grp)
        xs1 = max(st[i, 0] + st[i, 2] for i in grp)
        if len(grp) >= 3 and xs1 - xs0 < w * 0.20:
            for i in grp:
                out[lab == i] = 0
        k += 1
    return out


def _runs(prof: np.ndarray, thr: float, max_gap: int):
    """在一条墨迹曲线上找"超过 thr 的段"，间隔小于 max_gap 的并成一串，返回 [(起, 止, 墨迹量)]。"""
    on = np.append(prof > thr, False)
    runs, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append([start, i])
            start = None
    groups = []
    for r in runs:
        if groups and r[0] - groups[-1][1] < max_gap:
            groups[-1][1] = r[1]
        else:
            groups.append(r[:])
    return [(g0, g1, float(prof[g0:g1].sum())) for g0, g1 in groups]


def text_bbox(gray: np.ndarray, fm: np.ndarray):
    """正文框 (x0, y0, x1, y1)，没有正文返回 None。
    先横着看：每一竖条的墨迹量，字列连成一串串密集的峰；墨迹量够多的串都算，紧贴左右图边的窄串（邻页残字、书口）不算。
    再在这个左右范围里竖着看：行也连成串，墨迹量太少的串（页码）不算。"""
    h, w = gray.shape
    ink = _clean_ink(gray, fm).astype(np.float32)
    col = np.convolve(ink[int(h * 0.03): int(h * 0.97)].sum(axis=0), np.ones(15) / 15, mode="same")
    groups = _runs(col, max(3.0, h * 0.008), int(w * COL_GAP))
    if not groups:
        return None
    big = max(g[2] for g in groups)
    edge = w * 0.04
    # 墨迹量够多的串都算正文（原档换条目时列间常空出一大段）；紧贴左右图边的窄串是邻页残字、书口，不算
    keep = [g for g in groups if g[2] >= big * KEEP_COL and not (g[1] <= edge or g[0] >= w - edge)]
    if not keep:
        return None
    xr = (min(g[0] for g in keep), max(g[1] for g in keep))
    band = ink[:, xr[0]:xr[1]]
    row = np.convolve(band.sum(axis=1), np.ones(3) / 3, mode="same")   # 竖向不多抹平：抹平会把正文和页码之间的空隙抹窄
    rg = _runs(row, max(1.0, (xr[1] - xr[0]) * 0.004), int(h * ROW_GAP))
    if not rg:
        return None
    big = max(g[2] for g in rg)
    keep = [g for g in rg if g[2] >= big * KEEP_ROW]                   # 墨迹量太少的小串不算
    while len(keep) > 1:                                               # 最下面一串又矮又窄、在页面下部：印的页码
        g0, g1, _ = keep[-1]
        cols = np.flatnonzero(band[g0:g1].sum(axis=0))
        if g0 > h * 0.8 and g1 - g0 < h * 0.018 and (len(cols) == 0 or cols[-1] - cols[0] < w * 0.20):
            keep.pop()
        else:
            break
    y0, y1 = min(g[0] for g in keep), max(g[1] for g in keep)
    if y1 >= h * 0.97:                                                 # 框拉到了页底：多半是手指外沿没认全，收到手指上沿
        rows = np.flatnonzero(fm[y0:y1, xr[0]:xr[1]].any(axis=1))
        # 手指从下面伸进来，到不了页高四分之三以上；再往上的是书口的暗边被认成手指，收了会丢下半截字（第 4118、4120、4124 页）
        if len(rows) and rows[0] > (y1 - y0) * 0.5 and y0 + rows[0] > h * 0.75:
            y1 = y0 + int(rows[0])
    return (xr[0], y0, xr[1], y1)


def ink_cut(gray: np.ndarray, fm: np.ndarray, box) -> float:
    """框外（图中间那块：四周各去 3%）还剩的字样墨迹，占框内墨迹的比例。高的页可能裁到了字，挑出来给人看。"""
    if box is None:
        return 0.0
    h, w = gray.shape
    ink = _clean_ink(gray, fm).astype(bool)
    core = np.zeros_like(ink)
    core[int(h * 0.03): int(h * 0.97), int(w * 0.03): int(w * 0.97)] = True
    inside = np.zeros_like(ink)
    inside[box[1]:box[3], box[0]:box[2]] = True
    return float((ink & core & ~inside).sum()) / max(int((ink & inside).sum()), 1)


def crop_page(gray: np.ndarray, fm: np.ndarray, single: bool = False, fixed=None):
    """裁到正文框外留 CROP_MARGIN；框外的手指、页码、邻页一起裁掉。框里还压着手指的不动，只记像素数。
    返回 (输出图, 正文框, 框内手指像素数)。空白页不裁，整页输出。fixed 是看图指定的框，直接用、不再留边。"""
    h, w = gray.shape
    box = fixed or text_bbox(gray, fm)
    g = gray
    finger_in = 0
    if box is not None:
        m = int(max(h, w) * CROP_MARGIN)
        mb = int(max(h, w) * CROP_MARGIN_BOTTOM)
        m, mb = (0, 0) if fixed else (m, mb)
        x0, y0 = max(0, box[0] - m), max(0, box[1] - m)
        x1, y1 = min(w, box[2] + m), min(h, box[3] + mb)
        g, f = gray[y0:y1, x0:x1], fm[y0:y1, x0:x1]
        finger_in = int((f > 0).sum())   # 框里还有手指的只记数、不盖白：认错时盖白会抹掉字
        box = (x0, y0, x1, y1)
    s = OUT_SCALE_SINGLE if single else OUT_SCALE
    out = cv2.resize(g, (int(round(g.shape[1] * s)), int(round(g.shape[0] * s))), interpolation=cv2.INTER_AREA)
    return out, box, finger_in


def scan(vol: int, a: int, b: int):
    doc = fitz.open(volume_pdf(vol))
    b = min(b, len(doc))
    out = PREP / f"scan_v{vol:02d}.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["vol", "pdf_page", "side", "gutter_x", "ink", "finger_px", "blank", "crop_box",
                     "finger_in_text", "ink_cut"])
        for p in range(a, b + 1):
            for side, g, fm, gx, fixed in pages_of(doc, vol, p):
                ink = ink_ratio(g, fm)
                _, box, fin = crop_page(g, fm, side == "S", fixed)
                wr.writerow([vol, p, side, gx, f"{ink:.5f}", int((fm > 0).sum()), int(ink < BLANK_INK),
                             "" if box is None else "%d,%d,%d,%d" % box, fin, f"{ink_cut(g, fm, box):.4f}"])
    print("wrote", out)


def export(vol: int, a: int, b: int):
    doc = fitz.open(volume_pdf(vol))
    od = PREP / "pages_clean" / f"v{vol:02d}"
    od.mkdir(parents=True, exist_ok=True)
    for p in range(a, min(b, len(doc)) + 1):
        for side, g, fm, _, fixed in pages_of(doc, vol, p):
            cv2.imwrite(str(od / f"v{vol:02d}_p{p:04d}{side}.png"), crop_page(g, fm, side == "S", fixed)[0])
    print("exported", od)


if __name__ == "__main__":
    cmd, vol = sys.argv[1], int(sys.argv[2])
    a = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    b = int(sys.argv[4]) if len(sys.argv) > 4 else 10**6
    {"scan": scan, "export": export}[cmd](vol, a, b)
