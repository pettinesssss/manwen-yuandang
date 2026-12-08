"""《荒字》《昃字》有广禄本当答案：算这两册在全书识别里的错字率（v2.1 的 10.4 第 3 条）。

用法：uv run python scripts/book_score.py <识别结果目录>
打分办法和 val_score.py 一样。训练用过的面和没用过的面（验证集）分开报，只有没用过的算数：训练过的页模型见过答案。
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import val_score as V  # noqa: E402
from book_ocr import load_results  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "01_data_prep/datasets"


def summarize(gold, res):
    """gold：标签记录；res：{页码: 识别记录}。→ {原档: Counter}，另加"合计"。没有识别结果的面按空结果算。"""
    out = defaultdict(Counter)
    for g in gold:
        r = res.get(g["page_1969"])
        s = V.score_page(g["label"], r["text"] if r else "")
        for k in (g["leaf"][:2], "合计"):
            out[k].update({"pages": 1, "missing": r is None, "chars": s["chars"], "dist": s["dist"],
                           "text_chars": s["text_chars"], "text_dist": s["text_dist"]})
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    res = load_results(sys.argv[1])
    for name, title in (("val", "没训练过的面（算数）"), ("train", "训练用过的面（只当参考）")):
        gold = [json.loads(x) for x in (DATA / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        print(title)
        for k, c in sorted(summarize(gold, res).items()):
            print(f"  {k}：{c['pages']} 面，错字率 {c['dist'] / c['chars']:.1%}，去掉涂改记号后 {c['text_dist'] / c['text_chars']:.1%}"
                  + (f"，缺 {c['missing']} 面" if c["missing"] else ""))


if __name__ == "__main__":
    main()
