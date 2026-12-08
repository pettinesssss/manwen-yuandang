"""出训练和验证数据文件：pairs.csv 里 ok=1 的面，按 split 列分进 train.jsonl / val.jsonl。

用法：uv run python scripts/make_datasets.py
图和标签原样搬：image 是单页图路径（相对项目根目录），label 一个字不改（训练标签不经 Claude 生成或清洗）。
每行还带固定指令 prompt，训练和识别都用它。
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAIRS = ROOT / "01_data_prep/gold/pairs.csv"
OUT = ROOT / "01_data_prep/datasets"

# v2.0 第 4 节阶段 2 的防幻觉固定指令，一字不差
PROMPT = (
    "You are a paleographic transcriber for 17th-century Old Manchu manuscripts (without diacritics). "
    "Transcribe the entire page strictly top-to-bottom, left-to-right into standardized NFC Möllendorff Latin "
    "transliteration. Do NOT modernize spelling into New Manchu. Output [BLANK] for empty pages, [DEL] for "
    "inked-out deletions, [PASTE] for pasted-over corrections, [INSERT] for interlinear additions, and "
    "[UNCLEAR] for obscured or illegible strokes. Output transliteration only."
)


def rows():
    with open(PAIRS, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r["ok"] == "1":
                yield r


def record(r):
    return {
        "id": f"p{int(r['page_1969']):04d}",
        "page_1969": int(r["page_1969"]),
        "leaf": f"{r['ce']}{r['side']}",
        "image": "01_data_prep/" + r["image"],
        "prompt": PROMPT,
        "label": r["label"],
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    out = {"train": [], "val": []}
    for r in rows():
        rec = record(r)
        if not (ROOT / rec["image"]).exists():
            sys.exit(f"图不见了：{rec['image']}")
        out[r["split"]].append(rec)
    for name, recs in out.items():
        with open(OUT / f"{name}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for rec in recs:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"{name}.jsonl：{len(recs)} 面，标签共 {sum(len(x['label']) for x in recs)} 字")


if __name__ == "__main__":
    main()
