"""第 4–5 天：数据文件原样搬、打分规则。"""
import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import val_score  # noqa: E402
from make_datasets import PROMPT  # noqa: E402

DS = ROOT / "01_data_prep/datasets"
PAIRS = ROOT / "01_data_prep/gold/pairs.csv"
need_data = pytest.mark.skipif(not (DS / "val.jsonl").exists() or not PAIRS.exists(), reason="本机数据不在")


@need_data
def test_datasets_copy_labels_verbatim():
    with open(PAIRS, encoding="utf-8-sig", newline="") as f:
        ok = [r for r in csv.DictReader(f) if r["ok"] == "1"]
    for split in ("train", "val"):
        recs = [json.loads(l) for l in (DS / f"{split}.jsonl").read_text(encoding="utf-8").splitlines() if l]
        want = [r for r in ok if r["split"] == split]
        assert len(recs) == len(want)
        for rec, r in zip(recs, want):
            assert rec["label"] == r["label"]  # 一个字不改
            assert rec["image"] == "01_data_prep/" + r["image"]
            assert rec["prompt"] == PROMPT
            assert (ROOT / rec["image"]).exists()
    assert len(ok) == 387 and sum(r["split"] == "val" for r in ok) == 70


def test_prompt_is_v20_instruction():
    v20 = (ROOT / "v2_0.md").read_text(encoding="utf-8")
    assert PROMPT in v20


def test_placeholder_counts_as_one_char():
    g = "abka [DEL: ilan] sunja [UNCLEAR] bi"
    t = val_score.tokens(g)
    assert len(t) == len("abka ") + 1 + len("ilan") + 1 + len(" sunja ") + 1 + len(" bi")
    assert val_score.strip_marks(t) == "abka ilan sunja bi"


def test_score_perfect_and_missing_marks():
    g = "abka [DEL: ilan] sunja"
    r = val_score.score_page(g, g)
    assert r["dist"] == 0 and r["ph_match"] == {"DEL:": 1}
    r = val_score.score_page(g, "abka ilan sunja")
    assert r["dist"] == 2 and r["text_dist"] == 0 and r["ph_match"] == {}  # 开头和收尾两个记号没出
    r = val_score.score_page(g, "")
    assert r["dist"] == r["chars"]


def test_whitespace_and_newlines_normalized():
    assert val_score.score_page("abka  sunja", "abka\nsunja\n")["dist"] == 0
