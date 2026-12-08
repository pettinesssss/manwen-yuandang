"""对不上的地方交 Codex（GPT）看原页图裁定：每页一次调用，给整页图和这一页的几处争议，要它照图写出印的是什么。

用法：uv run python scripts/ocr_judge.py <disputes.jsonl> <出 裁定.jsonl> [--workers N] [--agy gemini-4-hydrogen-low]
裁定按条追加写入，已裁过的条（编号+GPT 原文+对照原文）跳过，断了能接着跑。
每页的原始回答另存在 <裁定.jsonl 同目录>/judge_raw/（--agy 时是 judge_raw_agy/）。
--agy：改用 agy（Gemini）当裁判（第二裁判），只读看图，提示词和 GPT 的一样。
"""
import argparse
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import guanglu_ocr as g  # noqa: E402

HEAD = (
    "The attached image is a page of a printed book. Its Latin-script lines are Manchu transliteration. "
    "Two machine transcriptions of this page disagree at the places listed below. For each place, look at "
    "the image and write exactly what is printed there (the words between ⟦ and ⟧ in the line shown). "
    "Reading A and reading B may both be wrong. Keep diacritics (ū, š, ž ...), asterisks, parentheses, "
    "brackets, ellipsis, note markers like (註一), commas and periods exactly as printed. The scan is low "
    "resolution: when a letter is broken or faint (for example l looking like i), decide from the letter shapes "
    "together with the Chinese gloss printed under the word. Never change a spelling that is clearly printed, "
    "even if it looks unusual (words with * are deliberately unusual). If nothing is "
    "printed there, give an empty string. Do not read, run or modify anything; answer from the image only.\n"
    "Answer with one JSON object per line and nothing else: {\"id\": \"...\", \"reading\": \"...\"}\n\n"
)


def item_text(d):
    words = d["line_text"].split()
    # 在整行里标出正本这一段：按正本片段在行内找位置，找不到就只给两种读法
    seg = d["main"].split()
    marked = d["line_text"]
    if seg:
        for k in range(len(words) - len(seg) + 1):
            if words[k:k + len(seg)] == seg:
                marked = " ".join(words[:k] + ["⟦" + " ".join(seg) + "⟧"] + words[k + len(seg):])
                break
    else:
        marked += "   (A has nothing here; B inserts words near this line)"
    return f'id={d["id"]}  line {d["line"]}: {marked}\n  A: "{d["main"]}"\n  B: "{d["ref"]}"\n'


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("disputes")
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--agy", metavar="MODEL", help="改用 agy 的这个模型当裁判，如 gemini-4-hydrogen-low")
    a = ap.parse_args()
    out = Path(a.out)
    raw = out.parent / ("judge_raw_agy" if a.agy else "judge_raw")
    raw.mkdir(parents=True, exist_ok=True)
    done = set()  # 按条记：编号、GPT 原文、对照原文三样都一样才算裁过
    if out.exists():
        for l in open(out, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                done.add((r["id"], r.get("main"), r.get("ref")))
    by_page = {}
    for line in open(a.disputes, encoding="utf-8"):
        d = json.loads(line)
        if (d["id"], d["main"], d["ref"]) not in done:
            by_page.setdefault(d["page"], []).append(d)
    lock = threading.Lock()

    def one(page):
        items = by_page[page]
        byid = {d["id"]: d for d in items}
        vol, pno = map(int, page.split("_"))
        prompt = HEAD + "\n".join(item_text(d) for d in items)
        ans = raw / f"{page}.ans"
        if a.agy:  # 图存成文件让它打开，不是附件；"什么都别读"改成"别的都别读"
            prompt = prompt.replace("The attached image", "The image").replace(
                "Do not read, run or modify anything;", "Do not read, run or modify anything else;")
            txt = g.agy_page(g.render(vol, pno), raw / f"_{page}.png", a.agy, raw / f"{page}.log", prompt=prompt)
            ans.write_text(txt, encoding="utf-8")
        else:
            txt = g.codex_page(g.render(vol, pno), raw / f"_{page}.png", ans, raw / f"{page}.log", prompt=prompt)
        ids = {d["id"] for d in items}
        got = []
        for l in txt.splitlines():
            m = re.search(r"\{.*\}", l)
            if m:
                try:
                    r = json.loads(m.group(0))
                except json.JSONDecodeError:
                    continue
                if r.get("id") in ids and isinstance(r.get("reading"), str):
                    got.append(r)
        with lock:
            with open(out, "a", encoding="utf-8") as f:
                for r in got:
                    d = byid[r["id"]]
                    f.write(json.dumps({"id": r["id"], "main": d["main"], "ref": d["ref"], "reading": r["reading"]},
                                       ensure_ascii=False) + "\n")
        print(f"{page}: {len(got)}/{len(items)}", flush=True)

    print(f"要裁的 {sum(len(v) for v in by_page.values())} 处，{len(by_page)} 页")
    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(one, list(by_page)))


if __name__ == "__main__":
    main()
