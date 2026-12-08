import csv
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_manifest as BM  # noqa: E402
import jmzd_pages as J  # noqa: E402


def test_book_page_anchors():
    """人工读过的页码：PDF 页 + 左右 → 书上页码。"""
    segs = BM.load_segments()
    cases = [(33, "R", 1), (34, "L", 2), (41, "R", 17), (161, "R", 257),
             (162, "R", 261), (181, "L", 298), (240, "L", 416), (317, "R", 571)]
    for p, side, n in cases:
        assert BM.book_page(segs, 1, p, side) == n
    assert BM.book_page(segs, 1, 33, "L") is None


def test_book_page_other_vols():
    """第 2–10 册：Claude 2026-12-01 看图读过的页码（含第 4 册跳过插页、重拍之后，第 10 册单页、跳过重扫之后）。"""
    segs = BM.load_segments()
    cases = [(2, 3, "R", 573), (2, 280, "L", 1126), (3, 3, "R", 1133), (3, 120, "L", 1366), (3, 235, "L", 1596),
             (4, 3, "R", 1597), (4, 110, "L", 1810), (4, 223, "L", 2032), (4, 224, "R", 2035),
             (10, 727, "S", 5328), (10, 728, "S", 5329), (10, 731, "S", 5330)]
    for v, p, side, n in cases:
        assert BM.book_page(segs, v, p, side) == n, (v, p, side)
    assert BM.book_page(segs, 4, 124, "R") is None   # 没印页码的插页
    assert BM.book_page(segs, 4, 137, "L") is None   # 重拍的对页
    assert BM.book_page(segs, 10, 729, "S") is None  # 重扫的单页


def test_vol_pages_cover_book():
    vols = BM.load_vols()
    assert vols[1][:2] == (1, 572) and vols[10][:2] == (4603, 5378)
    for v in range(1, 10):
        assert vols[v][1] + 1 == vols[v + 1][0]
    assert BM.vol_of(vols, 573) == 2 and BM.vol_of(vols, 5379) is None


def test_ce_ranges():
    ces = BM.load_ce()
    assert BM.ce_of(ces, 1) == "荒字"
    assert BM.ce_of(ces, 294) == "荒字"
    assert BM.ce_of(ces, 295) == "昃字"
    assert BM.ce_of(ces, 571) == "昃字"
    assert BM.ce_of(ces, 572) == "昃字"
    assert BM.ce_of(ces, 573) == ""


@pytest.mark.skipif(not (ROOT / "01_data_prep/manifest.csv").exists(), reason="台账还没生成")
def test_manifest_complete():
    rows = list(csv.DictReader(open(ROOT / "01_data_prep/manifest.csv", encoding="utf-8-sig")))
    pages = [int(r["page_1969"]) for r in rows]
    assert pages == list(range(1, 5379))
    missing = {int(r["page_1969"]) for r in rows if r["note"] == "PDF 缺页"}
    assert missing == {258, 259, 2559, 3597}   # 见 page_segments.csv
    if not (ROOT / "01_data_prep/pages_clean").exists():
        pytest.skip("单页图不在（不进 git），只查台账本身")
    for r in rows:
        if r["file"]:
            assert (ROOT / "01_data_prep" / r["file"]).exists(), r["file"]


def _synthetic_spread(fold_x=1380, w=2592, h=1944):
    img = np.full((h, w, 3), (120, 200, 230), np.uint8)  # 黄纸（BGR）
    rng = np.random.default_rng(0)
    for x0, x1 in ((400, 1150), (1600, 2350)):            # 左右两块正文
        for cx in range(x0, x1, 70):
            for cy in range(250, 1500, 90):
                if rng.random() < 0.7:
                    cv2.line(img, (cx, cy), (cx, cy + 60), (20, 20, 40), 6)
    cv2.line(img, (fold_x, 0), (fold_x, h), (70, 120, 140), 8)  # 中缝折痕
    return img


def test_find_gutter_on_fold():
    img = _synthetic_spread()
    gx = J.find_gutter(J.flatten(img), cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    assert abs(gx - 1380) <= 10


def test_finger_mask_ignores_ink():
    img = _synthetic_spread()
    h = img.shape[0]
    cv2.ellipse(img, (700, h), (220, 120), 0, 180, 360, (110, 120, 220), -1)   # 从下边伸进来的手指
    cv2.line(img, (1800, h - 300), (1800, h - 100), (30, 40, 120), 7)          # 下部一笔暗红墨迹
    m = J.finger_mask(img)
    assert m[h - 40, 700] == 255
    assert m[h - 200, 1800] == 0


def _synthetic_page(w=1300, h=1944):
    g = np.full((h, w), 235, np.uint8)
    for x in range(400, 900, 70):                                   # 正文：几列竖笔画
        for y in range(200, 1600, 90):
            cv2.line(g, (x, y), (x + 8, y + 60), 20, 6)
    cv2.line(g, (620, 1780), (680, 1780), 30, 5)                    # 页码那样的一小块
    cv2.ellipse(g, (250, h), (160, 110), 0, 180, 360, 60, -1)       # 白光下偏灰的手指，从下边伸进来
    for x in (30, 45, 60):                                          # 书口几道细线
        cv2.line(g, (x, 20), (x, h - 20), 90, 2)
    return g


def test_crop_keeps_text_drops_finger_number_edges():
    g = _synthetic_page()
    fm = np.zeros_like(g)
    box = J.text_bbox(g, fm)
    assert box is not None
    x0, y0, x1, y1 = box
    assert x0 <= 400 and x1 >= 901 and y0 <= 200 and y1 >= 1613     # 正文一点不少（最右一笔到第 901 列、最下一笔到第 1613 行左右）
    assert x0 > 100                                                  # 书口线不在框里
    assert y1 < 1760                                                 # 页码、手指不在框里
    out, cbox, fin = J.crop_page(g, fm)
    assert fin == 0 and J.ink_cut(g, fm, cbox) < 0.01


def test_blank_threshold():
    blank = np.full((1500, 1100), 235, np.uint8)
    assert J.ink_ratio(blank) < J.BLANK_INK
    text = blank.copy()
    for x in range(300, 800, 60):
        cv2.line(text, (x, 200), (x, 1100), 20, 8)
    assert J.ink_ratio(text) > J.BLANK_INK


def test_single_scan_neighbor_is_whited():
    """第 10 册单页扫描：隔壁页的字盖白、正文不动，中缝有点歪也找得准。"""
    h, w = 3300, 2550
    img = np.full((h, w, 3), 250, np.uint8)
    for y in range(h):  # 中缝：从上到下的暗带，斜率 0.02
        x = int(2150 + 0.02 * (y - h / 2))
        img[y, x - 10:x + 10] = 170
    for y in range(700, 2900, 60):
        for x in range(400, 2000, 120):
            img[y:y + 45, x:x + 12] = 20
        img[y:y + 45, 2400:2412] = 20  # 隔壁页的一列
    _, g, fm, gx = J.split_spread(img, "R")[0]
    assert abs(gx - 2150) < 25
    assert (g[:, 2250:] == 255).all() and (g[710:740, 402:410] < 110).all()
    assert J.text_bbox(g, fm)[2] < 2100
    assert (J.split_spread(img)[0][1][710:740, 2402:2410] < 110).all()  # 不说隔壁在哪边就不盖


def test_page_fixes_used_by_manifest():
    """修正表：种类和值写法对，空白判定进了台账，验证用的页一页没动。"""
    fixes = J.load_fixes()
    rows = {int(r["page_1969"]): r for r in csv.DictReader(open(ROOT / "01_data_prep/manifest.csv", encoding="utf-8-sig"))}
    for (n, kind), v in fixes.items():
        assert kind in ("blank", "box", "gutter") and len(v.split(",")) == (4 if kind == "box" else 1)
        if kind == "blank":
            assert rows[n]["blank"] == v
        elif kind == "box":
            assert rows[n]["crop_box"] == v and rows[n]["blank"] == "0"
        else:
            assert rows[n]["gutter_x"] == v and rows[n]["side"] == "L"
    import json
    used = {n: {json.loads(x)["page_1969"] for x in p.read_text(encoding="utf-8").splitlines()}
            for n in ("train", "val") if (p := ROOT / f"01_data_prep/datasets/{n}.jsonl").exists()}
    fixed = {n for n, _ in fixes}
    assert not used.get("val", set()) & fixed
    assert used.get("train", set()) & fixed <= {295}  # 原来判成空白，改成有字以后才配上答案的
