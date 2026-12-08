"""拿验证集给识别结果打分：错字率，占位符单算一项。

用法：uv run python scripts/val_score.py <结果目录> [<结果目录> ...]
结果目录里每面一个 <id>.txt（id 见 val.jsonl）。分数写进各目录的 score.json，并打印一行合计。

打分办法（Claude 定）：
- 两边都做 NFC 规范化，换行当空格，连续空白并成一个。
- 错字率 = 编辑距离 / 标准答案字数。占位符的开头（如 `[DEL: `）和收尾的 `]` 各算一个字，
  `[UNCLEAR]` 这种整个算一个字，免得一个占位符按七八个字母计分。
- 另算"去掉占位符的错字率"：两边的占位符记号都拿掉、里面的字留着再比，看纯文字认得怎么样。
- 占位符单算：按种类数个数，每面每种取两边较少的那个算"对上"，报对上几个、标准答案几个、多出几个。
- 没有结果文件的面按空结果算（错字率 100%）。
"""
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ocr_score import align  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
VAL = ROOT / "01_data_prep/datasets/val.jsonl"

KINDS = ["DEL:", "DEL2:", "INSERT:", "PASTE:", "DEL", "UNCLEAR", "PASTE", "BLANK"]
CODE = {k: chr(0xE000 + i) for i, k in enumerate(KINDS)}
CLOSE = chr(0xE0FF)
NAME = {v: k for k, v in CODE.items()}
OPEN_RE = re.compile(r"\[\s*(DEL2|DEL|INSERT|PASTE)\s*:\s*")
WHOLE_RE = re.compile(r"\[\s*(DEL|UNCLEAR|PASTE|BLANK)\s*\]")


def norm(s):
    s = unicodedata.normalize("NFC", s or "")
    return " ".join(s.split())


def tokens(s):
    """占位符换成单个记号字符。没配对的 `]` 照样算收尾记号。"""
    s = WHOLE_RE.sub(lambda m: CODE[m.group(1)], norm(s))
    s = OPEN_RE.sub(lambda m: CODE[m.group(1) + ":"], s)
    return s.replace("]", CLOSE)


def strip_marks(t):
    return " ".join("".join(" " if (c in NAME or c == CLOSE) else c for c in t).split())


def kinds(t):
    return Counter(NAME[c] for c in t if c in NAME)


def score_page(gold, hyp):
    g, h = tokens(gold), tokens(hyp)
    d, _ = align(g, h)
    gs, hs = strip_marks(g), strip_marks(h)
    d2, _ = align(gs, hs)
    kg, kh = kinds(g), kinds(h)
    return {"chars": len(g), "dist": d, "text_chars": len(gs), "text_dist": d2,
            "ph_gold": dict(kg), "ph_hyp": dict(kh),
            "ph_match": {k: min(kg[k], kh[k]) for k in kg if kh[k]}}


def load_val():
    with open(VAL, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def score_dir(d, val):
    pages, tot = [], Counter()
    pg, ph, pm = Counter(), Counter(), Counter()
    missing = 0
    for rec in val:
        p = d / f"{rec['id']}.txt"
        if not p.exists():
            missing += 1
        r = score_page(rec["label"], p.read_text(encoding="utf-8") if p.exists() else "")
        pages.append({"id": rec["id"], "cer": r["dist"] / max(1, r["chars"]), **r})
        for k in ("chars", "dist", "text_chars", "text_dist"):
            tot[k] += r[k]
        pg.update(r["ph_gold"])
        ph.update(r["ph_hyp"])
        pm.update(r["ph_match"])
    out = {
        "pages": len(val), "missing": missing,
        "cer": tot["dist"] / tot["chars"], "text_cer": tot["text_dist"] / tot["text_chars"],
        "ph_gold": sum(pg.values()), "ph_hyp": sum(ph.values()), "ph_match": sum(pm.values()),
        "ph_by_kind": {k: {"gold": pg[k], "hyp": ph[k], "match": pm[k]} for k in KINDS if pg[k] or ph[k]},
        "per_page": pages,
    }
    (d / "score.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    val = load_val()
    for d in map(Path, sys.argv[1:]):
        if not d.is_dir():
            print(f"{d}: 没有这个文件夹，跳过")
            continue
        s = score_dir(d, val)
        print(f"{d}: 错字率 {s['cer']:.2%}  去掉占位符 {s['text_cer']:.2%}  "
              f"占位符对上 {s['ph_match']}/{s['ph_gold']}（多出 {s['ph_hyp'] - s['ph_match']}）  "
              f"缺结果 {s['missing']} 面")


if __name__ == "__main__":
    main()
