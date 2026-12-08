"""合成页：转写转满文字母、标签来源、不碰验证集那几卷。"""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from manchu_script import to_manchu, word  # noqa: E402

R2025 = ROOT / "00_raw_sources/mic7ch/r2025_test.parquet"
MANROTO = ROOT / "04_diff_and_qa/qianlong_index/manroto_norm.tsv"
SYNTH = ROOT / "01_data_prep/synth/v2/synth.jsonl"


def test_basic_letters():
    assert word("be") == "ᠪᡝ"
    assert word("amba") == "ᠠᠮᠪᠠ"
    assert word("fi") == "ᠸᡳ"          # f 在 i 前写成 w 那个字母
    assert word("fa") == "ᡶᠠ"
    assert word("ging") == "ᡤᡳᠩ"   # ng 是一个字母
    assert to_manchu("han, be") == word("han") + ", " + word("be")


def test_dotless_keeps_letter_body():
    """去圈点只抹圈和点：he/ge 去掉以后和 ke 一样，和 ka 不一样（第一版合成页换错的就是这个）。"""
    import numpy as np
    import synth_pages as sp
    fonts = [sp.Font(f) for f in sp.FONTS if f.exists()]
    if not fonts:
        pytest.skip("本机没有满文字体")

    def same(f, a, b):
        ims = [f.word_bitmap(w, True)[0] for w in (a, b)]
        crop = []
        for im in ims:
            ys, xs = np.nonzero(im > 100)
            crop.append(im[ys.min():ys.max() + 1, xs.min():xs.max() + 1] > 100)
        return crop[0].shape == crop[1].shape and (crop[0] != crop[1]).mean() < 0.02

    for f in fonts:
        assert same(f, "ehe", "eke") and same(f, "ehe", "ege")
        assert same(f, "hendu", "kendu") and same(f, "doro", "toro") and same(f, "gurun", "kurun")
        assert not same(f, "ehe", "aka")


def test_page_is_repeatable_and_label_matches_plan():
    import random
    import synth_pages as sp
    fonts = [sp.Font(f) for f in sp.FONTS if f.exists()]
    if not fonts:
        pytest.skip("本机没有满文字体")
    stream = [(w, i % 40 == 0) for i, w in enumerate("han hendume geren beise ambasa cooha be gaifi jihe manggi".split() * 200)]
    a = sp.render_page(stream, 0, fonts, random.Random(5), [(640, 1400)])
    b = sp.render_page(stream, 0, fonts, random.Random(5), [(640, 1400)])
    assert a[1] == b[1] and (a[0] == b[0]).all()
    words = re.sub(r"\[(DEL|INSERT): |[\],.○]", " ", a[1]).split()
    src = [w for w, _ in stream]
    assert len(words) > 60 and words[:30] == src[:30]


@pytest.mark.skipif(not R2025.exists(), reason="本机数据不在")
def test_matches_real_archive_words():
    import pyarrow.parquet as pq
    import unicodedata
    rows = pq.read_table(R2025, columns=["roman", "manchu"]).to_pylist()
    bad = [r for r in rows if word(unicodedata.normalize("NFC", r["roman"].lower()).replace(" ", ""))
           != r["manchu"].replace(" ", "").replace("ᡵ", "ᠷ")]
    assert not bad, bad[:5]


@pytest.mark.skipif(not SYNTH.exists() or not MANROTO.exists(), reason="本机数据不在")
def test_synth_labels_only_manroto_words_outside_val_volumes():
    allowed, banned = set(), set()
    for line in MANROTO.read_text(encoding="utf-8").splitlines()[1:]:
        f = line.split("\t")
        if not f[0].isdigit():
            continue
        (banned if 101 <= int(f[0]) // 1000000 <= 116 else allowed).update(f[4].split())
    recs = [json.loads(l) for l in SYNTH.read_text(encoding="utf-8").splitlines()[:300]]
    for r in recs:
        assert len(re.findall(r"\[(?:DEL|INSERT): ", r["label"])) == r["label"].count("[") == r["label"].count("]")
        for w in re.sub(r"\[(DEL|INSERT): |[\],.○]", " ", r["label"]).split():
            assert w in allowed, w
    # 用到的连续三词组不该只在第 1–16 卷出现过（粗查：拿标签里的长句去禁用卷全文里找）
    banned_text = " ".join(l.split("\t")[4] for l in MANROTO.read_text(encoding="utf-8").splitlines()[1:]
                           if l.split("\t")[0].isdigit() and 101 <= int(l.split("\t")[0]) // 1000000 <= 116)
    hits = n = 0
    for r in recs:
        ws = re.sub(r"\[(DEL|INSERT): |[\],.○]", " ", r["label"]).split()
        for i in range(0, max(0, len(ws) - 8), 8):
            hits += " ".join(ws[i:i + 8]) in banned_text
            n += 1
    assert hits / n < 0.002  # 八个词连着一样的只有卷首题名、职衔这类套话（实测约 0.03%）


@pytest.mark.skipif(not SYNTH.exists(), reason="本机数据不在")
def test_synth_never_repeats_validation_text():
    """所有合成页的标签，没有一处连续八个词和验证集标准答案相同。"""
    def grams(label):
        ws = re.sub(r"\[(DEL2?|INSERT|PASTE): |\[UNCLEAR\]|[\],.○]", " ", label).split()
        return {tuple(ws[i:i + 8]) for i in range(len(ws) - 7)}
    val = set().union(*(grams(json.loads(l)["label"]) for l in
                        (ROOT / "01_data_prep/datasets/val.jsonl").read_text(encoding="utf-8").splitlines()))
    hit = [r["id"] for r in map(json.loads, SYNTH.read_text(encoding="utf-8").splitlines()) if grams(r["label"]) & val]
    assert not hit, hit[:5]
