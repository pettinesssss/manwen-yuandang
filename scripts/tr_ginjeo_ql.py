"""ginjeo 拿不准的几处，到乾隆本《满文老档》同一句看写的是什么（2026-12-07 制作人要的"看后世同样位置怎么写"，做法 Claude 定）。

乾隆本重抄时把州名分写（g'ai jeo 盖州、hai jeo 海州、gin jeo / ginjeo），年号也照汉字写（giya jing 嘉靖）。
每处拿前后 10 个满文词去乾隆本找最像的一段（ql_index 的指纹查找），再逐词对齐，取对上 ginjeo 的那个（些）词。
用法：python scripts/tr_ginjeo_ql.py   输出 05_translation/run/ginjeo/qianlong.jsonl 和屏幕上的对照
"""
import difflib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ql_index as qi  # noqa: E402
import tr_ginjeo as g  # noqa: E402

W = 10


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    q = qi.Qianlong()
    back = {v: k for k, v in g.SHOW.items()}
    vs = [json.loads(l) for l in (g.OUT / "verdicts.jsonl").read_text(encoding="utf-8").splitlines()]
    out = []
    for x in vs:
        if x["place"] != "拿不准":
            continue
        t = json.loads((g.RUN / back.get(x["ce"], x["ce"]) / "out" / f"{x['page']}.json").read_text(encoding="utf-8"))
        toks = [str(w.get("tok", "")).rstrip("*").lower() for w in t["gloss"]]
        i = int(x["i"])
        a0 = max(0, i - W)
        win = toks[a0:i + W + 1]
        c = q.candidates(win, top=1)
        rec = {k: x[k] for k in ("ce", "page", "i", "now")}
        if not c:
            rec.update(ql="（乾隆本里没找到这一句）")
        else:
            score, a, z = c[0]
            a, z = max(0, a - 4), min(len(q.toks), z + 4)
            qw = [w for w, _, _ in q.toks[a:z]]
            sk = lambda ws: [w.translate(qi.SEARCH_MAP).replace(" ", "") for w in ws]
            sm = difflib.SequenceMatcher(None, sk(win), sk(qw), autojunk=False)
            hit, j = None, i - a0
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if i1 <= j < i2:
                    hit = qw[j1 + (j - i1)] if op == "equal" else " ".join(qw[j1:j2])
                    break
            _, vol, page, ln = q.where(a)
            rec.update(ql=hit or "（对不上）", ql_where=qi.fmt_loc(vol, page, ln), score=score,
                       ql_text=" ".join(qw), orig=" ".join(win))
        out.append(rec)
        print(f"{x['ce']} {x['page']} 第{i}词 现作{x['now'][:2]} → 乾隆本作「{rec['ql']}」  {rec.get('ql_where', '')}")
        print("   原档：", rec.get("orig", ""))
        print("   乾隆：", rec.get("ql_text", ""))
    with open(g.OUT / "qianlong.jsonl", "w", encoding="utf-8") as fo:
        for r in out:
            fo.write(json.dumps(r, ensure_ascii=False) + chr(10))


if __name__ == "__main__":
    main()
