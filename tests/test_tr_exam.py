"""满译汉考试脚本的测试（不调模型）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tr_exam_pick as tp  # noqa: E402
import tr_exam_run as tr  # noqa: E402
import tr_exam_score as ts  # noqa: E402


def test_chrf():
    assert round(ts.chrf("甲乙丙丁戊", "甲乙丙丁戊")) == 100
    assert ts.chrf("甲乙丙", "子丑寅") == 0
    assert 0 < ts.chrf("甲乙丙丁", "甲乙戊己") < 100
    assert round(ts.chrf("甲乙，丙丁。", "甲乙丙丁")) == 100  # 标点不算


def test_content_hit():
    assert ts.content("說了") & ts.content("说")       # 简繁一样算
    assert not ts.content("的") - {"的"}               # 只有虚字时退回全部字
    assert not (ts.content("把你") & ts.content("把人"))  # 「把」是虚字，不算命中


def test_extract_json():
    assert tr.extract_json('好的。\n{"a": 1}\n完') == {"a": 1}
    assert tr.extract_json("没有") is None


def test_page_text():
    p = {"lines": [[{"m": "ama", "z": "父", "p": ""}, {"leaf": "20b/21a"}, {"mark": "(註)"}, {"m": "han", "z": "汗", "p": "."}]]}
    text, words = tp.page_text(p)
    assert text == "ama (註) han." and [w["m"] for w in words] == ["ama", "han"]
    assert tp.sentences_of("a b. c d. e") == ["a b.", "c d.", "e."]
