import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hold_compare as H  # noqa: E402


def test_paired_counts_and_interval():
    m, lo, hi, up, down = H.paired([0.5, 0.5, 0.5, 0.5], [0.7, 0.7, 0.505, 0.4])
    assert abs(m - 0.07625) < 1e-9 and (up, down) == (2, 1) and lo <= m <= hi


def test_c_counts_as_zero():
    assert H.score({"分级": "C", "相似度": "0.430"}) == 0.0
    assert H.score({"分级": "B", "相似度": "0.430"}) == 0.43


def test_pages_from_file_or_list(tmp_path):
    import book_ocr as B
    f = tmp_path / "p.txt"
    f.write_text("73 74,80", encoding="utf-8")
    assert B.parse_pages(str(f)) == {73, 74, 80} == B.parse_pages("73,74,80")
