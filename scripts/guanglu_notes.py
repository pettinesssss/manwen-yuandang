"""广禄本书末附录二（各页 (註) 的释文）交 Codex（GPT）读成表：每条注一行 JSON。

用法：uv run python scripts/guanglu_notes.py <出目录> [--workers N]
每页存 <册>_<PDF页>.jsonl（GPT 原样回答里解析出的条目）和 .log；已有的跳过。
合并后的总表：<出目录>/notes.jsonl，每条加上 vol、pdf_page。
"""
import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import guanglu_ocr as g  # noqa: E402

APPENDIX2 = {1: (167, 175), 2: (324, 339)}
PROMPT = (
    "The attached image is a page of an appendix of notes in a 1970 Taiwanese book (traditional Chinese with some "
    "Latin-script Manchu). Each note is headed by a page reference like 第 一 頁 and a marker like (註一), (註二) or (註). "
    "A page reference applies to the following notes until the next page reference; a note may continue from the "
    "previous page (then use null for page and note).\n"
    "For every note on this page output one JSON object per line, nothing else:\n"
    '{"page": <the 第N頁 number as an integer, or null if the note continues from the previous page>, '
    '"note": "<marker exactly, e.g. 註一 or 註>", '
    '"text": "<the full note text exactly as printed, traditional characters, Latin words with diacritics kept>", '
    '"type": "<one of: supplement (text or leaves supplied from another volume, 據某冊補入/補), '
    "added (text added later in the original, 另增加/增寫之文字), moved (text moved/re-arranged by the editors, 移排), "
    "lacuna (missing text, 缺文, ……), mongolian (Mongolian text), correction (a word should be read as another), "
    'other>", '
    '"start": {"page": <integer or null>, "line": <integer or null>, "words": "<Latin words at the start of the span, or empty>"}, '
    '"end": {"page": <integer or null>, "line": <integer or null>, "words": "<Latin words at the end of the span, or empty>"}, '
    '"source": "<the other volume/leaf the text was supplied from, e.g. 第十八冊洪字(R)一〇〇號下頁, or empty>"}\n'
    "For start/end use the page and line numbers the note states (自第七頁第十五行 ulai bujantai 起 → page 7, line 15, "
    "words \"ulai bujantai\"); if the note gives no line, use null; if it says 此處/至此, use null for line and empty words. "
    "Do not read, run or modify anything; answer from the image only."
)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(v, p) for v, (s, e) in APPENDIX2.items() for p in range(s, e + 1)]

    def one(job):
        v, p = job
        stem = f"{v}_{p:03d}"
        dst = out / f"{stem}.jsonl"
        if dst.exists() and dst.stat().st_size:
            return
        txt = g.codex_page(g.render(v, p), out / f"_{stem}.png", out / f"_{stem}.ans", out / f"{stem}.log", prompt=PROMPT)
        (out / f"_{stem}.ans").unlink(missing_ok=True)
        rows = []
        for l in txt.splitlines():
            m = re.search(r"\{.*\}", l)
            if m:
                try:
                    rows.append(json.loads(m.group(0)))
                except json.JSONDecodeError:
                    pass
        dst.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(f"{stem}: {len(rows)} 条", flush=True)

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(one, jobs))
    with open(out / "notes.jsonl", "w", encoding="utf-8") as f:
        for v, p in jobs:
            src = out / f"{v}_{p:03d}.jsonl"
            if src.exists():
                for l in open(src, encoding="utf-8"):
                    r = json.loads(l)
                    f.write(json.dumps({"vol": v, "pdf_page": p, **r}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
