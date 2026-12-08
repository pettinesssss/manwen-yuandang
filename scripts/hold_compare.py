"""留着没训的真原档页上比几个模型：同一页各自和乾隆本比，分级、相似度、陷进重复成对比。

用法：uv run python scripts/hold_compare.py <旧结果目录> <新结果目录> [<新结果目录> ...]
  例：uv run python scripts/hold_compare.py 03_ocr_outputs/book_r3 03_ocr_outputs/hold_r4_2_q8
只比 ql_hold.jsonl 里、几个目录都认了的页。C 级页找不到对应，相似度按 0 算（规则 Claude 定）。
目录也可以是 eval_lora.py --data ql_hold.jsonl 认出来的（一页一个 pNNNN.txt，加 meta.jsonl），读的时候换成同样的格式。
相似度不是错字率：乾隆本删改过的地方认得再准也对不上。它只能说明同一页谁认得更像。
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_grade  # noqa: E402
from book_ocr import load_results  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HOLD = ROOT / "01_data_prep/datasets/ql_hold.jsonl"


def score(row):
    return 0.0 if row["分级"] == "C" else float(row["相似度"])


def paired(old, new, n=2000):
    """(平均差, 95% 区间低, 高, 变好页数, 变差页数)，差 = 新 - 旧；页为单位重抽。差不到 0.01 的算没变。"""
    d = [b - a for a, b in zip(old, new)]
    rnd = random.Random(0)
    ms = sorted(sum(rnd.choices(d, k=len(d))) / len(d) for _ in range(n))
    return sum(d) / len(d), ms[int(n * .025)], ms[int(n * .975)], sum(x > .01 for x in d), sum(x < -.01 for x in d)


def load_dir(d):
    """识别结果：book_ocr 那种 vNN.jsonl，或 eval_lora 那种一页一个 txt。"""
    if not list(d.glob("p*.txt")):
        return load_results(d)
    lim = {m["id"]: m["hit_limit"] for m in map(json.loads, (d / "meta.jsonl").read_text(encoding="utf-8").splitlines())}         if (d / "meta.jsonl").exists() else {}
    out = {}
    for r in map(json.loads, HOLD.read_text(encoding="utf-8").splitlines()):
        f = d / f"{r['id']}.txt"
        if f.exists():
            out[r["page_1969"]] = {"page": r["page_1969"], "vol": int(r["image"].split("/v")[1][:2]), "ce": r["leaf"], "image": r["image"].removeprefix("01_data_prep/"),
                                   "text": f.read_text(encoding="utf-8"), "finish": "length" if lim.get(r["id"]) else "stop"}
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dirs = [Path(x) for x in sys.argv[1:]]
    res = [load_dir(d) for d in dirs]
    hold = [json.loads(l)["page_1969"] for l in HOLD.read_text(encoding="utf-8").splitlines() if l.strip()]
    pages = [p for p in hold if all(p in r for r in res)]
    print(f"留着的 {len(hold)} 页，几个目录都认了的 {len(pages)} 页")
    base = None
    for d, r in zip(dirs, res):
        rows = [row for row, _ in book_grade.grade_all([r[p] for p in pages], 12)]
        s = [score(x) for x in rows]
        g = {k: sum(x["分级"] == k for x in rows) for k in "ABC"}
        bad = sum("陷进重复" in x["说明"] for x in rows)
        print(f"{d.name}：A {g['A']}、B {g['B']}、C {g['C']}，陷进重复 {bad} 页，相似度平均 {sum(s) / len(s):.1%}（C 算 0），"
              f"中位 {sorted(s)[len(s) // 2]:.1%}，比上的词 {sum(int(x['比上的词数'] or 0) for x in rows)}，"
              f"写法差别 {sum(int(x['写法差别'] or 0) for x in rows)}")
        if base is None:
            base = s
        else:
            m, lo, hi, up, down = paired(base, s)
            print(f"  比 {dirs[0].name}：平均 {m * 100:+.1f} 个百分点（95% 区间 {lo * 100:+.1f} 到 {hi * 100:+.1f}），变好 {up} 页，变差 {down} 页")


if __name__ == "__main__":
    main()
