"""满译汉考试出题（translation_flow.md 第 8 节）。

用法：python scripts/tr_exam_pick.py
从广禄本三层（05_translation/guanglu3/pages.jsonl）挑 4 段、每段连续 3 页：打仗、赏罚、对话、专名多各一段，
两册各两段（Claude 定）。出到 05_translation/exam/（书在版权期，不进 git）：
  exam.json             挑了哪几段、为什么
  input/<页>.txt        给模型的转写（逐词汉字去掉，叶码去掉，书上的记号留着）
  input/<页>.ctx.txt    上一页末两句、下一页头两句（只看不译）
  answer/<页>.json      答案：每个词的广禄本逐词汉字、这一页的广禄本汉译
  cards/<页>.json|md    查词卡（tr_card.py --no-man，不带广禄本句对）
"""
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_card as tc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
G3 = ROOT / "05_translation" / "guanglu3"
EXAM = ROOT / "05_translation" / "exam"
RUN = 3
# 题材靠广禄本汉译里的字粗挑（Claude 定）；专名多看词典外的词有几个
THEMES = {"打仗": "兵攻戰殺城陣敗圍砍射", "赏罚": "賞罰罪功責鞭罷降升陞賜", "对话": None, "专名多": None}
BAD = re.compile(r"^[A-Z]")  # 叶码带字母的是从别册插进来的（第 1 册里的 B 叶和第 2 册重复），不出题


def page_text(p):
    """逐词汉字去掉、叶码去掉，词、标点、书上的记号照排；同时返回每个词在卡里对应的词序号。"""
    lines, words = [], []
    for ln in p["lines"]:
        out = []
        for w in ln:
            if "leaf" in w:
                continue
            if "mark" in w:
                out.append(w["mark"])
                continue
            out.append(w["m"] + w["p"])
            words.append(w)
        lines.append(" ".join(out))
    return "\n".join(lines), words


def sentences_of(text):
    """按 . 断句（广禄本转写里的句点），给上下文用。"""
    return [s.strip().rstrip(".") + "." for s in re.split(r"(?<=\.)\s", text.replace("\n", " ")) if s.strip(" .")]


def main():
    pages = [json.loads(ln) for ln in (G3 / "pages.jsonl").read_text(encoding="utf-8").splitlines()]
    ix = tc.build_index()
    info = []
    for p in pages:
        text, words = page_text(p)
        toks = [t for t, _ in tc.read_page(text)]
        items, _ = ix.lookup(toks)
        bad = any(BAD.match(w.get("leaf", "")) for ln in p["lines"] for w in ln)
        zh = p["zh"]
        score = {k: sum(zh.count(c) for c in v) for k, v in THEMES.items() if v}
        score["对话"] = zh.count("「")
        score["专名多"] = sum(it["oov"] for it in items)
        info.append({"key": p["key"], "vol": p["vol"], "n": len(toks), "bad": bad, "score": score,
                     "text": text, "words": words, "zh": zh, "toks": toks, "page": p})
    # 每段连续 3 页（同一册、页号相连、都不是插页）；按题材分数（每词）挑最高的，不重叠，每册两段
    runs = []
    for i in range(len(info) - RUN + 1):
        g = info[i:i + RUN]
        if len({x["vol"] for x in g}) == 1 and all(not x["bad"] for x in g) and \
                g[-1]["page"]["pdf_page"] - g[0]["page"]["pdf_page"] == RUN - 1:
            runs.append(i)
    picked, used, per_vol = [], set(), {1: 0, 2: 0}
    for th in THEMES:
        best = max((i for i in runs if not used & set(range(i - RUN + 1, i + RUN)) and per_vol[info[i]["vol"]] < 2),
                   key=lambda i: sum(x["score"][th] for x in info[i:i + RUN]) / sum(x["n"] for x in info[i:i + RUN]))
        used.add(best)
        per_vol[info[best]["vol"]] += 1
        picked.append({"theme": th, "keys": [x["key"] for x in info[best:best + RUN]],
                       "book_pages": [f"第 {x['vol']} 册书第 {x['page']['book_page']} 页" for x in info[best:best + RUN]],
                       "score": sum(x["score"][th] for x in info[best:best + RUN]),
                       "words": sum(x["n"] for x in info[best:best + RUN])})
        # 段内各页的上下文：上一页末两句、下一页头两句（段首段尾也取书上的邻页）
    for d in ("input", "answer", "cards"):
        (EXAM / d).mkdir(parents=True, exist_ok=True)
    pos = {x["key"]: k for k, x in enumerate(info)}
    files = []
    for g in picked:
        for key in g["keys"]:
            k = pos[key]
            x = info[k]
            prev = sentences_of(info[k - 1]["text"])[-2:] if k > 0 and info[k - 1]["vol"] == x["vol"] else []
            nxt = sentences_of(info[k + 1]["text"])[:2] if k + 1 < len(info) and info[k + 1]["vol"] == x["vol"] else []
            (EXAM / "input" / f"{key}.txt").write_text(x["text"] + "\n", encoding="utf-8")
            (EXAM / "input" / f"{key}.ctx.txt").write_text(
                "【上一页末尾】\n" + (" ".join(prev) or "（无）") + "\n\n【下一页开头】\n" + (" ".join(nxt) or "（无）") + "\n",
                encoding="utf-8")
            # 答案按卡里的词序排：一个广禄本词正常对一个卡词；万一拆出几个，汉字记在第一个上
            ans = []
            for w in x["words"]:
                ts = [t for t, _ in tc.read_page(w["m"])]
                ans += [{"tok": t, "z": w["z"] if j == 0 else "", "m": w["m"]} for j, t in enumerate(ts)]
            assert [a["tok"] for a in ans] == x["toks"], key
            (EXAM / "answer" / f"{key}.json").write_text(json.dumps(
                {"key": key, "theme": g["theme"], "gloss": ans, "zh": x["zh"]}, ensure_ascii=False, indent=1), encoding="utf-8")
            files.append(str(EXAM / "input" / f"{key}.txt"))
    (EXAM / "exam.json").write_text(json.dumps(picked, ensure_ascii=False, indent=1), encoding="utf-8")
    for g in picked:
        print(g["theme"], g["keys"], g["book_pages"], "分", g["score"], "词", g["words"])
    subprocess.run([sys.executable, str(ROOT / "scripts" / "tr_card.py"), *files, "--no-man", "--out", str(EXAM / "cards")],
                   check=True)


if __name__ == "__main__":
    main()
