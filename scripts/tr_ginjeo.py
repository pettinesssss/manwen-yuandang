"""ginjeo 逐处考证是錦州还是金州：出给 Neon 的分批材料、收它的结论（2026-12-07，制作人定派 Neon，做法 Claude 定）。

用法：
  python scripts/tr_ginjeo.py build [--per 30]   出 05_translation/run/ginjeo/batch_XX.md（交代 + 材料）
  python scripts/tr_ginjeo.py merge              收 batch_XX.out.md 里的 JSON 行，出 ginjeo/verdicts.jsonl 和 report.md
  python scripts/tr_ginjeo.py apply [--dry]      照 Neon 的结论换錦州、金州（制作人 2026-12-07 同意）；拿不准的不动

apply 怎么换：逐词那层这个词的汉义、names 里这一项、白话里对应的那一处一起换。白话里錦州/金州出现的次数和这一页 ginjeo 的个数
一样时按先后一一对上；对不上的页列出来不换。换完重新检查，不过的不变多才收；原稿存 run/<册>/before_ginjeo/，pages.jsonl 追加一行（"ginjeo": true）。
"""
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_card as tc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "05_translation" / "run"
OUT = RUN / "ginjeo"
SHOW = {"huang": "荒字", "ze": "昃字"}


def books():
    rows = list(csv.DictReader(open(ROOT / "01_data_prep" / "ce_list.csv", encoding="utf-8")))
    dates = {r["ce"]: r["dates"] for r in rows}
    return [(b, dates[SHOW.get(b, b)]) for b in ["huang", "ze"] + [r["ce"] for r in rows if r["ce"] not in ("荒字", "昃字")]]


def items():
    out = []
    for b, dates in books():
        for f in sorted((RUN / b / "out").glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            gl, bh = d.get("gloss", []), str(d.get("baihua", ""))
            hits = [i for i, g in enumerate(gl) if tc.norm(str(g.get("tok", ""))).startswith("ginjeo")]
            if not hits:
                continue
            toks = [str(g.get("tok", "")) for g in gl]
            man = []
            for i in hits:
                seg = toks[max(0, i - 25):i] + [f"【{toks[i]}】"] + toks[i + 1:i + 26]
                man.append({"i": i, "now": str(gl[i].get("zh", "")), "man": " ".join(seg)})
            spans = sorted({(max(0, m.start() - 80), m.end() + 80) for m in re.finditer("錦州|金州", bh)})
            merged = []
            for a, z in spans:
                if merged and a <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], z)
                else:
                    merged.append([a, z])
            bh_ex = " …… ".join(bh[a:z] for a, z in merged) if merged else bh[:300]
            out.append({"ce": SHOW.get(b, b), "page": f.stem, "dates": dates, "hits": man, "baihua": bh_ex})
    return out


BRIEF = """# 交代：考证《满文原档》里的 ginjeo 每一处是錦州还是金州

你是明清史和满文文献的考证助手。下面是台北故宫《满文原档》白话译文工程里，满文地名 ginjeo 出现的地方。
ginjeo 可以是**錦州**（辽西，明朝守到崇德七年即 1642 年三月）也可以是**金州**（辽东半岛南端，天命六年即 1621 年后金占辽东时归后金，之后毛文龙等明军在那一带反复出没）。两地相距很远，现在译文里是机器译的，要逐处定。

## 规矩
1. 不调用任何工具读写本地文件，不跑终端命令。可以上网查。
2. 每一处给一个结论：`錦州`、`金州`，或者 `拿不准`。拿不准就写拿不准，不许硬凑。
3. 理由要具体：靠的是上下文里一起出现的地名、人物、事件、年代（比如同句有旅順、復州、蓋州、南四衛，倾向金州；有寧遠、大凌河、松山、杏山、山海關、廣寧西边的进军路线，倾向錦州），还是靠史书。
4. 引书要给**书名、作者（或编者）、卷次或页码**；只见过搜索摘要、没读到原文的写明"只见摘要"。网址不用给。别编出处；编的要写明是推测。
5. 材料里"现在译作"是机器译文现在的写法，只供参考，不代表对。
6. 不评译文好坏，只定地名。

## 交回格式
先写一段总的说明（几句话），然后**每一处一行 JSON**，全部放在一个 ```jsonl 代码块里，字段：
{"ce": "册名", "page": "页号", "i": 词号, "place": "錦州|金州|拿不准", "why": "理由，一两句", "src": "引的书（书名、作者、卷页），没有就写 上下文"}
材料里每个【ginjeo】都要有一行，一行都不许漏；行数要等于下面写的处数。

"""


def render(chunk):
    cnt = sum(len(x["hits"]) for x in chunk)
    body = [BRIEF, f"## 材料（{len(chunk)} 页、{cnt} 处）\n"]
    for x in chunk:
        body.append(f"### {x['ce']} {x['page']}（这一册的年代：{x['dates']}）")
        for h in x["hits"]:
            body.append(f"- 第 {h['i']} 词，现在译作「{h['now']}」。满文：{h['man']}")
        body.append(f"- 白话（节选）：{x['baihua']}\n")
    return "\n".join(body), cnt


def build(per, limit=18000):
    """每批 per 页；一批超过 limit 字就对半拆成 a、b（agy -p 走命令行，太长会报 Argument list too long）"""
    OUT.mkdir(parents=True, exist_ok=True)
    its = items()
    for n, k in enumerate(range(0, len(its), per), 1):
        parts = [its[k:k + per]]
        while any(len(render(c)[0]) > limit for c in parts):
            parts = [h for c in parts for h in ((c[:len(c) // 2], c[len(c) // 2:]) if len(render(c)[0]) > limit else (c,))]
        for j, c in enumerate(parts):
            name = f"batch_{n:02d}{'abcdefgh'[j] if len(parts) > 1 else ''}.md"
            txt, cnt = render(c)
            (OUT / name).write_text(txt, encoding="utf-8")
            print(f"{name}  {len(c)} 页 {cnt} 处  {len(txt)} 字")
    print(f"共 {len(its)} 页 {sum(len(x['hits']) for x in its)} 处")


def merge():
    want = {(x["ce"], x["page"], h["i"]): h["now"] for x in items() for h in x["hits"]}
    got = {}
    for f in sorted(OUT.glob("batch_*.out.md")):
        for blk in re.findall(r"```jsonl?\s*\n(.*?)```", f.read_text(encoding="utf-8"), re.S):
            for ln in blk.splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    v = json.loads(ln)
                    got[(v["ce"], v["page"], int(v["i"]))] = v
                except (ValueError, KeyError):
                    print("读不了的一行：", f.name, ln[:80])
    miss = [k for k in want if k not in got]
    extra = [k for k in got if k not in want]
    with open(OUT / "verdicts.jsonl", "w", encoding="utf-8") as fo:
        for k in want:
            if k in got:
                fo.write(json.dumps({**got[k], "now": want[k]}, ensure_ascii=False) + "\n")
    c = Counter(got[k]["place"] for k in want if k in got)
    ch = Counter((want[k][:2], got[k]["place"]) for k in want if k in got)
    print(f"应有 {len(want)} 处，收到 {len(want) - len(miss)}，漏 {len(miss)}，多出 {len(extra)}；结论 {dict(c)}")
    print("现在写法 → 结论：", dict(ch))
    for k in miss[:20]:
        print("漏：", k)


# Neon 拿不准的 30 处，到乾隆本《满文老档》同一句看写法（tr_ginjeo_ql.py，Claude 2026-12-07 逐条看过对齐，制作人同意照办）：
# 乾隆本写 g'ai jeo 的换蓋州、hai jeo 海州、gi jeo 薊州、giya jing 嘉靖、ginjeo 而那里是辽南四卫的换金州；
# 乾隆本没找到同一句或写法分不开的，制作人定"留原文"，白话写 ginjeo。None = 不由脚本换（呂字 p3459 乾隆本作 gincihiyan「光亮」，退回 Hydrogen 重翻）
QL = {("張字", "p0868", 33): "蓋州", ("張字", "p0993", 52): "蓋州", ("來字", "p1178", 52): "蓋州",
      ("來字", "p1179", 68): "蓋州", ("來字", "p1179", 70): "金州", ("來字", "p1195", 37): "蓋州",
      ("盈字", "p1680", 72): "蓋州", ("盈字", "p1680", 78): "蓋州", ("寒字", "p1790", 0): "蓋州",
      ("滿附三", "p4266", 152): "蓋州", ("收字", "p1934", 13): "海州", ("調字", "p3051", 36): "薊州",
      ("洪字", "p2224", 17): "嘉靖", ("洪字", "p2270", 10): "嘉靖", ("洪字", "p2270", 28): "嘉靖",
      ("洪字", "p2271", 102): "嘉靖", ("洪字", "p2272", 69): "嘉靖", ("洪字", "p2273", 72): "嘉靖",
      ("洪字", "p2273", 92): "嘉靖", ("洪字", "p2273", 108): "嘉靖", ("洪字", "p2273", 144): "嘉靖",
      ("洪字", "p2275", 14): "嘉靖",
      ("張字", "p1070", 3): "ginjeo", ("來字", "p1147", 23): "ginjeo", ("來字", "p1147", 25): "ginjeo",
      ("來字", "p1147", 39): "ginjeo", ("來字", "p1147", 41): "ginjeo", ("宙字", "p2123", 18): "ginjeo",
      ("洪字", "p2275", 141): "ginjeo", ("呂字", "p3459", 109): None}

# 白话里錦州/金州比 ginjeo 多的页，第几处对第几个 ginjeo（Claude 2026-12-07 看过原文定）：
# 張字 p0983 第三处"把餘一衛打發到錦州去"对的是 ioi emu ui …，不是 ginjeo
# 張字 p1070 第二处"錦州（keioi）"对的是 keioi；洪字 p2270 第三处对 jinjeo、p2272 第二处对 hiyacin（这两个也像嘉靖，不归 ginjeo，留给通读）
OCC = {("張字", "p0983"): [0, 1], ("張字", "p1070"): [0], ("洪字", "p2270"): [0, 1], ("洪字", "p2272"): [0]}


def apply(dry):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tr_run as tr
    back = {v: k for k, v in SHOW.items()}
    pg = {}
    for ln in (OUT / "verdicts.jsonl").read_text(encoding="utf-8").splitlines():
        x = json.loads(ln)
        pg.setdefault((x["ce"], x["page"]), {})[int(x["i"])] = x["place"]
    for (ce, key, i), place in QL.items():  # Neon 拿不准的，照乾隆本同一句的写法（tr_ginjeo_ql.py）
        if place:
            pg[(ce, key)][i] = place
    stat, skip, touched = Counter(), [], {}
    for (ce, key), vs in pg.items():
        b = back.get(ce, ce)
        d = RUN / b
        out = d / "out" / f"{key}.json"
        old_text = out.read_text(encoding="utf-8")
        t = json.loads(old_text)
        gl, bh = t.get("gloss", []), str(t.get("baihua", ""))
        hits = [i for i, g in enumerate(gl) if tc.norm(str(g.get("tok", ""))).startswith("ginjeo")]
        todo = {i: p for i, p in vs.items() if p != "拿不准" and not str(gl[i].get("zh", "")).startswith(p)}
        if not todo:
            continue
        occ = list(re.finditer("錦州|金州", bh))
        if (ce, key) in OCC:  # 白话多出来的錦州不是 ginjeo，手工核过对应哪一处
            occ = [occ[j] for j in OCC[(ce, key)]]
        if len(occ) != len(hits):
            skip.append(f"{ce} {key}：白话里錦州/金州 {len(occ)} 处，满文 ginjeo {len(hits)} 处，对不上")
            continue
        chars = list(bh)
        for i, place in todo.items():
            m = occ[hits.index(i)]
            chars[m.start():m.end()] = list(place)
            gl[i]["zh"] = place + str(gl[i].get("zh", ""))[2:]
            for n in t.get("names", []):
                if n.get("i") == i and str(n.get("zh", "")).strip()[:2] in ("錦州", "金州"):
                    n["zh"] = place + str(n["zh"]).strip()[2:]
        card = json.loads((d / "cards" / f"{key}.json").read_text(encoding="utf-8"))
        of = sum(p["fail"] for p in tr.tk.check(card, json.loads(old_text), tr.GLOSSARY, tr.NAMES)["problems"])
        t["baihua"] = "".join(chars)
        rep = tr.tk.check(card, t, tr.GLOSSARY, tr.NAMES)
        if sum(p["fail"] for p in rep["problems"]) > of:
            skip.append(f"{ce} {key}：换完检查问题变多")
            continue
        stat["收的页"] += 1
        stat["换的处数"] += len(todo)
        if dry:
            continue
        before = d / "before_ginjeo" / f"{key}.json"
        if not before.exists():
            before.parent.mkdir(exist_ok=True)
            before.write_text(old_text, encoding="utf-8")
        out.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
        last = None
        for ln in (d / "pages.jsonl").read_text(encoding="utf-8").splitlines():
            x = json.loads(ln)
            if x["key"] == key:
                last = x
        touched.setdefault(b, []).append(json.dumps({**last, "pass": rep["pass"], "problems": rep["problems"],
                                                     "wenyan": rep["wenyan_per100"], "ginjeo": True}, ensure_ascii=False))
    for b, lines in touched.items():
        with open(RUN / b / "pages.jsonl", "a", encoding="utf-8") as f:
            f.write(chr(10).join(lines) + chr(10))
        tr.report(b, tr.book_pages(b))
    print(("（只数没写）" if dry else "") + "，".join(f"{k} {v}" for k, v in stat.items()))
    for x in skip:
        print("没换：", x)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["build"]:
        build(int(sys.argv[sys.argv.index("--per") + 1]) if "--per" in sys.argv else 30)
    elif sys.argv[1:2] == ["apply"]:
        apply("--dry" in sys.argv)
    elif sys.argv[1:2] == ["merge"]:
        merge()
    else:
        print(__doc__)
