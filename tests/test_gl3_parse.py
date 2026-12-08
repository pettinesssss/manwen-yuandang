"""广禄本三层拆分的测试。书在版权期，汉字用占位字。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import gl3_parse as gp  # noqa: E402


def test_parse_line():
    fixes = []
    items = gp.parse_line("ilibubi{甲} ulai{乙}. 20b/21a hend uhe{丙}, uweihude*{丁}… (註) (ume){戊} sere{}", fixes)
    assert items[0] == {"m": "ilibubi", "z": "甲", "p": ""}
    assert items[1]["p"] == "."
    assert items[2] == {"leaf": "20b/21a"}
    assert items[3] == {"m": "henduhe", "z": "丙", "p": ","} and fixes == ["hend uhe → henduhe"]
    assert items[4] == {"m": "uweihude*", "z": "丁", "p": "…"} and items[5] == {"mark": "(註)"}
    assert items[6]["m"] == "(ume)" and items[7] == {"m": "sere", "z": "", "p": ""}


def test_marks_and_split_words():
    fixes = []
    items = gp.parse_line("buu{甲}.* tere{乙} ) ○(suw ayan{丙}(註二) muj an ggao{丁} B14a/B14b 70b /71a gai", fixes)
    assert items[0] == {"m": "buu", "z": "甲", "p": ".*"} and items[1]["m"] == "tere"
    assert items[2] == {"mark": ")"} and items[3] == {"mark": "○"}
    assert items[4] == {"m": "(suwayan", "z": "丙", "p": "(註二)"}
    assert items[5] == {"m": "mujanggao", "z": "丁", "p": ""}
    assert [x.get("leaf") for x in items[6:9]] == ["B14a/B14b", "70b", "/71a"]
    assert items[9] == {"m": "gai", "z": "", "p": "", "nobrace": True}
    assert fixes == ["(suw ayan → (suwayan", "muj an ggao → mujanggao"]


def test_parse_page(tmp_path):
    p = tmp_path / "v1_p040.md"
    p.write_text("### 对照\n\nama{甲} han{乙}  \nR100a/3a i{丙}\n\n### 汉译\n\n天地\n玄黃\n\n### 说明\n\n无。\n", encoding="utf-8")
    pg = gp.parse_page(p)
    assert (pg["vol"], pg["book_page"], pg["zh"], pg["notes"]) == (1, 17, "天地玄黃", "")
    assert pg["lines"][1][0] == {"leaf": "R100a/3a"}


def test_glued_leaf_and_marks():
    fixes = []
    items = gp.parse_line("R100b/R100a(註三)hanggūbai{甲} siren(註){乙} 10a/10b(dobori{丙} ○(ilan{丁} waliYambi{戊} (fu)*{己}", fixes)
    assert items[:3] == [{"leaf": "R100b/R100a"}, {"mark": "(註三)"}, {"m": "hanggūbai", "z": "甲", "p": ""}]
    assert items[3] == {"m": "siren", "z": "乙", "p": "(註)"}
    assert items[4] == {"leaf": "10a/10b"} and items[5]["m"] == "(dobori"
    assert items[6] == {"mark": "○"} and items[7]["m"] == "(ilan"
    assert items[8]["m"] == "waliyambi" and items[9]["m"] == "(fu)*"
    assert len(fixes) == 5


def test_leaf_digit_fix():
    """叶码里 1、0 认成 l、o 的改回来，贴着的 (註二) 拆成记号（荒字书第 1 页 2/Rloob，2026-12-01 补）。"""
    fixes = []
    items = gp.parse_line("tumen{甲} 2/Rloob(註二) isinjiha{乙} R99/R103 B2Oa/127", fixes)
    assert items[1:3] == [{"leaf": "2/R100b"}, {"mark": "(註二)"}]
    assert items[4] == {"leaf": "R99/R103"} and items[5] == {"leaf": "B20a/127"}
    assert fixes == ["叶码 2/Rloob → 2/R100b", "叶码 B2Oa/127 → B20a/127"]
    assert gp.fix_leaf("R85/R83") == "R85/R83" and gp.fix_leaf("lo/ab") == "10/ab"
