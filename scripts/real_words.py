"""把 mic7ch 公开的真实满文单词图整理成训练用的 words.jsonl（格式同 train.jsonl）。

用法：uv run python scripts/real_words.py
来源（都在 00_raw_sources/mic7ch/，不进 git）：
- r2025_test.parquet：mic7ch/manchu-2025-0033 的 test 部分，753 张从刻本、档案截的真实单词图（Apache-2.0）。
  同一个数据集的 6 万张合成图上游 ManchuOCR 没写许可，不用。
- cursive_v1/、cursive_v2.parquet：mic7ch/cursive_v1、cursive_v2，约 2300 张草书手写单词图（CC BY 4.0，用了要署名）。
图在数据集里是"竖排逆时针转 90 度"横放的，这里顺时针转回竖排，和真页方向一致。
转写只做机械的统一：转小写、NFC，别的一个字不改（v2_1.md 3.3）。
"""
import csv
import io
import json
import sys
import unicodedata
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_datasets import PROMPT  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "00_raw_sources/mic7ch"
OUT = ROOT / "01_data_prep/synth/words"
V1_URL = "https://huggingface.co/datasets/mic7ch/cursive_v1/resolve/main/test/"


def items():
    for x in pq.read_table(SRC / "r2025_test.parquet").to_pylist():
        yield "r2025", x["im"]["bytes"], x["roman"]
    for x in pq.read_table(SRC / "cursive_v2.parquet").to_pylist():
        yield "cv2", x["image"]["bytes"], x["roman"]
    for r in csv.DictReader(open(SRC / "cursive_v1/metadata.csv", encoding="utf-8")):
        p = SRC / "cursive_v1" / r["file_name"]
        if not p.exists():
            urllib.request.urlretrieve(V1_URL + urllib.request.quote(r["file_name"]), p)
        yield "cv1", p.read_bytes(), r["roman"]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    (OUT / "img").mkdir(parents=True, exist_ok=True)
    recs, n = [], {}
    for src, data, roman in items():
        im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            continue
        im = cv2.rotate(im, cv2.ROTATE_90_CLOCKWISE)
        n[src] = n.get(src, 0) + 1
        name = f"{src}_{n[src]:05d}.png"
        cv2.imwrite(str(OUT / "img" / name), im)
        recs.append({"id": name[:-4], "image": f"01_data_prep/synth/words/img/{name}", "prompt": PROMPT,
                     "label": unicodedata.normalize("NFC", roman.strip().lower())})
    with open(OUT / "words.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(n, len(recs))


if __name__ == "__main__":
    main()
