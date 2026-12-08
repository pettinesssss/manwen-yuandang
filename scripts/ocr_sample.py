"""抽查 GPT 识别：随机抽页做本机对照 + GPT 裁定，算 GPT 的词错率和 95% 置信区间。

用法：
  uv run python scripts/ocr_sample.py draw  <出 sample.csv> [--per-vol 20] [--seed 20261130]
      两册各抽 per-vol 页，另外各排 15 页候补（主样本里有页对照没认出时按顺序顶上）。
  uv run python scripts/ocr_sample.py stats <sample.csv> <对照目录> <disputes.jsonl> <裁定.jsonl> <正本目录> [--rulings2 第二裁判.jsonl]
      只算样本页：每处不一致，裁定 ≠ 正本原文就算正本错一处（按正本那段的词数计），
      裁定 ≠ 对照就算对照错一处。词错率 = 错的词数 / 正本总词数。
      给了 --rulings2：两位裁判都判错才算错；两位读法不一样的另报一个数，并给"有一位判错就算"的上限。
      置信区间按页重抽（bootstrap 1 万次），同一页里的错扎堆也不会把把握说大；另给按词算的 Clopper-Pearson 上限作参考。
"""
import argparse
import csv
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from guanglu_ocr import BODY  # noqa: E402
from ocr_compare import FOLIO_IN, canon, load_rulings, ruling_for  # noqa: E402


def draw(a):
    rng = random.Random(a.seed)
    rows = []
    for vol in (1, 2):
        pages = list(range(BODY[vol][0], BODY[vol][1] + 1))
        pick = rng.sample(pages, a.per_vol + 15)
        for k, p in enumerate(pick):
            rows.append({"vol": vol, "pdf_page": p, "stem": f"{vol}_{p:03d}", "role": "main" if k < a.per_vol else f"spare{k - a.per_vol + 1}"})
    with open(a.out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"抽了 {len(rows)} 页（含候补）→ {a.out}")


def chosen(sample, ref_dir, per_vol):
    """每册取主样本里对照认出的页，缺的按候补顺序补齐。返回 (页列表, 被换掉的页)。"""
    out, dropped = [], []
    for vol in ("1", "2"):
        got = []
        for r in (r for r in sample if r["vol"] == vol):  # 文件里主样本在前、候补按顺序在后
            if (Path(ref_dir) / f"{r['stem']}.txt").exists():
                if len(got) < per_vol:
                    got.append(r["stem"])
            elif r["role"] == "main":
                dropped.append(r["stem"])
        out += got
    return out, dropped


def clopper_upper(k, n, conf=0.95):
    lo, hi = k / n, 1.0
    from math import comb
    def cdf(p):
        return sum(comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))
    for _ in range(60):
        mid = (lo + hi) / 2
        if cdf(mid) > 1 - conf:
            lo = mid
        else:
            hi = mid
    return hi


def tally(pages, main_dir, disputes, rul, rul2=None):
    """逐页数错。rul2 给了时两位裁判都判错才算错（main_err），有一位判错算 any_err；第二裁判没裁到的只按 GPT 的算。"""
    per = {p: {"words": len((Path(main_dir) / f"{p}.txt").read_text(encoding="utf-8").split()), "main_err": 0,
               "any_err": 0, "one_err": 0, "ref_err": 0, "unjudged": 0, "unjudged2": 0, "items": [], "conflicts": []}
           for p in pages}
    for l in open(disputes, encoding="utf-8"):
        d = json.loads(l)
        if d["page"] not in per:
            continue
        s = per[d["page"]]
        r = ruling_for(rul, d)
        if r is None:
            s["unjudged"] += 1
            continue
        if FOLIO_IN.findall(d["main"]) != FOLIO_IN.findall(r):  # 会改动叶码的裁定不采用，也不算数
            continue
        rs = [canon(r)]
        if rul2 is not None:
            r2 = ruling_for(rul2, d)
            if r2 is None or FOLIO_IN.findall(d["main"]) != FOLIO_IN.findall(r2):
                s["unjudged2"] += 1
            else:
                rs.append(canon(r2))
        wrong = [x != canon(d["main"]) for x in rs]
        n = max(1, len(d["main"].split()))
        if all(wrong):
            s["main_err"] += n
            s["items"].append((d["main"], d["ref"], *rs))
        if any(wrong):
            s["any_err"] += n
        if len(rs) == 2 and wrong[0] != wrong[1]:
            s["one_err"] += 1
        if len(rs) == 2 and rs[0] != rs[1]:
            s["conflicts"].append((d["main"], d["ref"], *rs))
        if all(x != canon(d["ref"]) for x in rs):
            s["ref_err"] += max(1, len(d["ref"].split()))
    return per


def boot_ci(per, key, n=10000):
    """按页重抽的 95% 区间。"""
    rng = random.Random(1)
    vals = list(per.values())
    boot = sorted(sum(x[key] for x in smp) / max(1, sum(x["words"] for x in smp))
                  for smp in ([rng.choice(vals) for _ in vals] for _ in range(n)))
    return boot[int(n * 0.025) - 1], boot[int(n * 0.975) - 1]


def stats(a):
    sample = list(csv.DictReader(open(a.sample, encoding="utf-8-sig")))
    per_vol = sum(1 for r in sample if r["role"] == "main") // 2
    pages, dropped = chosen(sample, a.ref, per_vol)
    per = tally(pages, a.main, a.disputes, load_rulings(a.rulings), load_rulings(a.rulings2) if a.rulings2 else None)
    W = sum(s["words"] for s in per.values())
    E = sum(s["main_err"] for s in per.values())
    U = sum(s["unjudged"] for s in per.values())
    print(f"样本 {len(pages)} 页（第一册 {sum(p.startswith('1_') for p in pages)}、第二册 {sum(p.startswith('2_') for p in pages)}），"
          f"共 {W} 词；对照没认出、换成候补的主样本页：{', '.join(dropped) or '无'}")
    lo, hi = boot_ci(per, "main_err")
    who = "两位裁判都判错的" if a.rulings2 else "GPT 正本错"
    print(f"{who} {E} 词，GPT 词错率 {E / W:.3%}；按页重抽 95% 区间 {lo:.3%} – {hi:.3%}；"
          f"按词算 95% 上限 {clopper_upper(E, W):.3%}")
    if a.rulings2:
        A = sum(s["any_err"] for s in per.values())
        lo, hi = boot_ci(per, "any_err")
        C = sum(len(s["conflicts"]) for s in per.values())
        print(f"两位裁判读法不一致 {C} 处（只有一位判 GPT 错的 {sum(s['one_err'] for s in per.values())} 处）；"
              f"有一位判错就算错时（上限）错 {A} 词，词错率 {A / W:.3%}，按页重抽 95% 区间 {lo:.3%} – {hi:.3%}")
        print(f"第二裁判没裁到的不一致 {sum(s['unjudged2'] for s in per.values())} 处（这些只按 GPT 的裁定算）")
    G = Path(a.ref).parent
    src = {p: next((n for n in ("q27", "hyd", "ds") if (G / n / f"{p}.txt").exists()), "?") for p in pages}
    for n, name in (("q27", "本机 27B"), ("hyd", "Hydrogen 低档"), ("ds", "DeepSeek 低档")):
        ps = [p for p in pages if src[p] == n]
        if ps:
            w, e = sum(per[p]["words"] for p in ps), sum(per[p]["ref_err"] for p in ps)
            print(f"对照 {name}：{len(ps)} 页 {w} 词，错 {e} 词，词错率 {e / w:.3%}")
    print(f"没裁定的不一致 {U} 处。省略号写成 …… 还是 ...... 不算错（标签里都换成占位符）")
    if a.rulings2:
        print("GPT 错的地方（GPT 原文 | 对照 | GPT 裁定 | 第二裁判）：")
        for p in pages:
            for it in per[p]["items"]:
                print(f"  {p}: {it[0]!r} | {it[1]!r} | {it[2]!r} | {it[3]!r}")
        print("两位裁判读法不一致的地方（GPT 原文 | 对照 | GPT 裁定 | 第二裁判）：")
        for p in pages:
            for it in per[p]["conflicts"]:
                print(f"  {p}: {it[0]!r} | {it[1]!r} | {it[2]!r} | {it[3]!r}")
    else:
        print("GPT 错的地方（GPT 原文 | 对照 | 看图裁定）：")
        for p in pages:
            for it in per[p]["items"]:
                print(f"  {p}: {it[0]!r} | {it[1]!r} | {it[2]!r}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draw")
    d.add_argument("out")
    d.add_argument("--per-vol", type=int, default=20)
    d.add_argument("--seed", type=int, default=20261130)
    s = sub.add_parser("stats")
    for k in ("sample", "ref", "disputes", "rulings", "main"):
        s.add_argument(k)
    s.add_argument("--rulings2", help="第二裁判的裁定（逗号隔开几个文件）")
    a = ap.parse_args()
    draw(a) if a.cmd == "draw" else stats(a)


if __name__ == "__main__":
    main()
