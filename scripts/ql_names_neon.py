"""专名按乾隆本写法查出来译法不一的组，交 Neon 判该写哪个汉字（2026-12-08 制作人说"先判"，做法 Claude 定）。

用法：python scripts/ql_names_neon.py build      出 05_translation/run/qlnames/batch_XX.md（交代 + 材料）
      bash 05_translation/run/qlnames/run.sh      三批一组交 agy Neon 高档，回答存 batch_XX.out.md
      python scripts/ql_names_neon.py merge      收结论，出 qlnames/verdicts.jsonl
组 = （原档满文词，乾隆本对上的写法），只收译法不一致的（≥2 处、最多那种不到九成），和 ql_book.py names 同一套挑法。
每组给：乾隆本前后几个词、各种现译和次数、每种现译一处例子（满文前后、白话那句）。只出材料、收结论，不改译文。
"""
import json
import re
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ql_book as Q  # noqa: E402

OUT = Q.RUN / "qlnames"
LIMIT = 29000  # agy -p 走命令行，交代按 UTF-8 算超过约 32000 字节会报 Argument list too long（中文一字 3 字节）

BRIEF = """# 交代：照乾隆本《满文老档》的写法，判定专名该写哪个汉字

你是明清史和满文文献的考证助手。下面是台北故宫《满文原档》白话译文工程里，译名前后不一的专名。
每一组是同一个原档满文词，而且乾隆朝重抄的《满文老档》在同一句同一位置写法一样（乾隆本把汉语借词、人名照汉字读音重拼，
如 g'ai jeo = 蓋州、fan = 范、dzung bing guwan = 總兵官、giya jing = 嘉靖、ciyanši = 僉事），所以多半是同一个人、地方或官名。
现在机器译文给了好几种写法，要你判定该统一成哪个。

## 规矩
1. 不调用任何工具读写本地文件，不跑终端命令。可以上网查。
2. 每组给一个结论：
   * 一个汉字写法（用正体字）：这一组都该写成它。可以是现译里的一种，也可以是现译里没有的（比如现译都是音译，其实是官名）。
   * `看上下文`：这一组其实是不同的人或东西碰巧同写，不能统一。理由里写清怎么分。
   * `拿不准`：查不到、定不了就写拿不准，不许硬凑。
3. 理由要具体：靠的是乾隆本的汉语读音、《清实录》《满文老档》译注本、《清史稿》等怎么写，还是靠上下文。
4. 引书给**书名、作者（或编者）、卷次或页码**；只见过搜索摘要、没读到原文的写明"只见摘要"。网址不用给。别编出处。
5. "现译"是机器译文现在的写法和次数，只供参考，次数多不代表对。汉人全名和单姓（李 / 李永芳）都出现时，判的是这个满文词本身该写什么（多半是姓）。
6. 不评译文好坏，只定写法。

## 交回格式
先写几句总的说明，然后**每组一行 JSON**，全部放在一个 ```jsonl 代码块里，字段：
{"g": 组号, "pick": "汉字写法|看上下文|拿不准", "why": "理由，一两句", "src": "引的书（书名、作者、卷页），没有就写 上下文"}
每一组都要有一行，一行都不许漏；行数要等于下面写的组数。

"""


def groups():
    grp = defaultdict(lambda: {"zh": Counter(), "ex": {}, "qctx": Counter(), "occ": []})
    for b in Q.books():
        f = Q.RUN / b / "ql.jsonl"
        if not f.exists():
            continue
        for ln in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(ln)
            if r["grade"] == "C":
                continue
            d = json.loads((Q.RUN / b / "out" / f"{r['key']}.json").read_text(encoding="utf-8"))
            gl, bh = d.get("gloss", []), str(d.get("baihua", ""))
            for n in d.get("names", []):
                i, zh = n.get("i"), str(n.get("zh") or "").strip()
                q = r["q"].get(str(i))
                if not isinstance(i, int) or not (0 <= i < len(gl)) or not zh or not q or len(q) < 2 \
                        or q[0] not in ("same", "spell", "minor", "sub"):
                    continue
                tok, qk = Q.nk(gl[i].get("tok", "")), Q.qkey(q)
                st, sq = Q.skel(tok), Q.skel(qk)
                if st == sq or SequenceMatcher(None, st, sq).ratio() < 0.5:
                    continue
                g = grp[(tok, qk)]
                g["zh"][zh] += 1
                qc = " ".join(" ".join(r["q"][str(k)][1:]) for k in range(i - 3, i + 4) if str(k) in r["q"])
                g["qctx"][qc] += 1
                j = bh.find(zh)
                g["occ"].append({"b": b, "key": r["key"], "i": i, "zh": zh, "qc": qc,
                                 "man": " ".join(str(x.get("tok", "")) for x in gl[max(0, i - 6):i + 7]),
                                 "bh": bh[max(0, j - 40):j + len(zh) + 40] if j >= 0 else "（白话里没找到这个写法）"})
                if zh not in g["ex"]:
                    man = " ".join(str(x.get("tok", "")) for x in gl[max(0, i - 6):i + 7])
                    j = bh.find(zh)
                    g["ex"][zh] = (f"{Q.SHOW.get(b, b)} {r['key']}", man,
                                   bh[max(0, j - 30):j + len(zh) + 30] if j >= 0 else "（白话里没找到这个写法）")
    out = []
    for (tok, qk), g in grp.items():
        t = sum(g["zh"].values())
        if t >= 2 and g["zh"].most_common(1)[0][1] / t < 0.9:
            out.append({"tok": tok, "ql": qk, **g})
    out.sort(key=lambda x: -sum(x["zh"].values()))
    # 组号认（原档词, 乾隆本写法），以第一次存的 groups.json 为准：换过字后有的组统一了、不再出现，别的组号不能跟着挪
    gj = OUT / "groups.json"
    fixed = {(y["tok"], y["ql"]): y["g"] for y in json.loads(gj.read_text(encoding="utf-8"))} if gj.exists() else {}
    nxt = max(fixed.values(), default=0)
    for x in out:
        if (x["tok"], x["ql"]) in fixed:
            x["g"] = fixed[(x["tok"], x["ql"])]
        else:
            nxt += 1
            x["g"] = nxt
    out.sort(key=lambda x: x["g"])
    return out


def render(chunk):
    body = [BRIEF, f"## 材料（{len(chunk)} 组）\n"]
    for x in chunk:
        body.append(f"### 第 {x['g']} 组：原档 {x['tok']}，乾隆本作 {x['ql']}")
        body.append(f"- 乾隆本这一处前后：{x['qctx'].most_common(1)[0][0]}")
        body.append("- 现译：" + "、".join(f"{z} {c} 处" for z, c in x["zh"].most_common(6)))
        for z, (where, man, bh) in list(x["ex"].items())[:4]:
            body.append(f"  - 「{z}」例：{where}；满文 {man}；白话 …{bh}…")
        body.append("")
    return "\n".join(body)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    gs = groups()
    done = set()  # 已经判回来的组不再发
    for f in OUT.glob("batch_*.out.md"):
        done |= {int(m) for m in re.findall(r'"g":\s*(\d+)', f.read_text(encoding="utf-8"))}
    n, cur = max([int(f.stem[6:8]) for f in OUT.glob("batch_*.out.md")] or [0]), []
    todo = [x for x in gs if x["g"] not in done]
    for x in todo + [None]:
        if x is not None and len(render(cur + [x]).encode("utf-8")) <= LIMIT:
            cur.append(x)
            continue
        if cur:
            n += 1
            (OUT / f"batch_{n:02d}.md").write_text(render(cur), encoding="utf-8")
            print(f"batch_{n:02d}.md  第 {cur[0]['g']}–{cur[-1]['g']} 组  {len(render(cur).encode()) } 字节")
        cur = [x] if x is not None else []
    (OUT / "groups.json").write_text(json.dumps([{**{k: x[k] for k in ("g", "tok", "ql")}, "zh": dict(x["zh"])} for x in gs],
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"共 {len(gs)} 组 {sum(sum(x['zh'].values()) for x in gs)} 处")


def merge():
    gs = {x["g"]: x for x in json.loads((OUT / "groups.json").read_text(encoding="utf-8"))}
    got = {}
    for f in sorted(OUT.glob("batch_*.out.md")):
        for blk in re.findall(r"```jsonl?\s*\n(.*?)```", f.read_text(encoding="utf-8"), re.S):
            for ln in blk.splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    v = json.loads(ln)
                    got[int(v["g"])] = v
                except (ValueError, KeyError):
                    print("读不了的一行：", f.name, ln[:80])
    with open(OUT / "verdicts.jsonl", "w", encoding="utf-8") as fo:
        for g, x in gs.items():
            if g in got:
                fo.write(json.dumps({**x, **got[g]}, ensure_ascii=False) + "\n")
    miss = [g for g in gs if g not in got]
    kind = Counter("看上下文" if v["pick"] == "看上下文" else "拿不准" if v["pick"] == "拿不准"
                   else ("现译里有" if v["pick"] in gs[g]["zh"] else "现译里没有") for g, v in got.items() if g in gs)
    print(f"应有 {len(gs)} 组，收到 {len(gs) - len(miss)}，漏 {len(miss)}：{miss[:20]}；结论 {dict(kind)}")


BRIEF2 = """# 交代：逐处给出专名的完整写法（第二轮）

你是明清史和满文文献的考证助手。台北故宫《满文原档》白话译文工程里，有些专名前后译法不一。
上一轮已经按乾隆朝重抄的《满文老档》（乾隆本把汉语借词、人名照汉字读音重拼，如 g'ai jeo = 蓋州、fan = 范、dzung bing guwan = 總兵官）
逐组判过，下面每组附上一轮的结论。这一轮要逐处定下来：这一处译文里现在的写法，该换成什么完整写法。

要逐处定的原因有两种：
* 上一轮结论只是名字里的一个字（如「站」「范」），而现译把整个名字写在一处（如「天水山」「萬文程」），要给出整个名字（「甜水站」「范文程」）。
* 上一轮判「看上下文」：同一个满文词指不同的人或东西，要逐处分开定。

## 规矩
1. 不调用任何工具读写本地文件，不跑终端命令。可以上网查。
2. 每处给 `new`：
   * 完整写法（正体字）：直接顶替这一处「现写」那串字。现写比名字多出的部分（如「固安縣」的「縣」、「正藍旗」的「藍旗」）照留在 new 里。
   * `不动`：现写已经对，或者这一处其实不是这个专名。
   * `拿不准`：定不了就写拿不准，不许硬凑。
3. 只改专名本身的写法，不改别的字，不评译文好坏。
4. why 一句话，说靠的是乾隆本读音、哪本书，还是上下文；引书写书名、卷页，只见摘要写明。别编出处。

## 交回格式
先写几句总的说明，然后**每处一行 JSON**，全部放在一个 ```jsonl 代码块里：
{"o": "处号", "new": "完整写法|不动|拿不准", "why": "一句话"}
每一处都要有一行，一行都不许漏；行数要等于下面写的处数。

"""


def second():
    """第二轮要逐处定的组：上一轮判看上下文的，和结论只是名字里一个字的。"""
    vs = {json.loads(ln)["g"]: json.loads(ln) for ln in (OUT / "verdicts.jsonl").read_text(encoding="utf-8").splitlines()}
    out = []
    for x in groups():
        v = vs[x["g"]]
        assert (v["tok"], v["ql"]) == (x["tok"], x["ql"]), x["g"]
        p, zh = v["pick"], x["zh"]
        frag = p not in ("看上下文", "拿不准") and (len(p) == 1 or max(len(z) for z in zh) >= len(p) + 2 or any("（" in z for z in zh))
        if p == "看上下文" or frag:
            for k, o in enumerate(x["occ"], 1):
                o["o"] = f"{x['g']}.{k}"
            out.append({**x, "v": v})
    return out


def render2(chunk):
    body = [BRIEF2, f"## 材料（{len(chunk)} 组 {sum(len(x['occ']) for x in chunk)} 处）\n"]
    for x in chunk:
        body.append(f"### 第 {x['g']} 组：原档 {x['tok']}，乾隆本作 {x['ql']}")
        body.append(f"- 上一轮结论：{x['v']['pick']}。{x['v']['why']}")
        for o in x["occ"]:
            body.append(f"- 处 {o['o']}：{Q.SHOW.get(o['b'], o['b'])} {o['key']}；现写「{o['zh']}」；满文 {o['man']}；乾隆本 {o['qc']}；白话 …{o['bh']}…")
        body.append("")
    return "\n".join(body)


def build2():
    d = OUT / "r2"
    d.mkdir(parents=True, exist_ok=True)
    gs = second()
    n, cur = 0, []
    for x in gs + [None]:
        if x is not None and len(render2(cur + [x]).encode("utf-8")) <= LIMIT:
            cur.append(x)
            continue
        if cur:
            n += 1
            (d / f"batch_{n:02d}.md").write_text(render2(cur), encoding="utf-8")
            print(f"r2/batch_{n:02d}.md  第 {cur[0]['g']}–{cur[-1]['g']} 组  {len(render2(cur).encode())} 字节")
        if x is not None and len(render2([x]).encode("utf-8")) > LIMIT:  # 一组太大就按长度切成几块发
            part = []
            for o in x["occ"] + [None]:
                if o is not None and len(render2([{**x, "occ": part + [o]}]).encode("utf-8")) <= LIMIT:
                    part.append(o)
                    continue
                n += 1
                y = {**x, "occ": part}
                (d / f"batch_{n:02d}.md").write_text(render2([y]), encoding="utf-8")
                print(f"r2/batch_{n:02d}.md  第 {x['g']} 组（拆） {part[0]['o']}–{part[-1]['o']} {len(render2([y]).encode())} 字节")
                part = [o]
            cur = []
            continue
        cur = [x] if x is not None else []
    occ = [{k: o[k] for k in ("o", "b", "key", "i", "zh")} | {"g": x["g"]} for x in gs for o in x["occ"]]
    (d / "occ.json").write_text(json.dumps(occ, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"共 {len(gs)} 组 {len(occ)} 处")


def merge2():
    d = OUT / "r2"
    occ = {o["o"]: o for o in json.loads((d / "occ.json").read_text(encoding="utf-8"))}
    got = {}
    for f in sorted(d.glob("batch_*.out.md")):
        for blk in re.findall(r"```jsonl?\s*\n(.*?)```", f.read_text(encoding="utf-8"), re.S):
            for ln in blk.splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    v = json.loads(ln)
                    got[str(v["o"])] = v
                except (ValueError, KeyError):
                    print("读不了的一行：", f.name, ln[:80])
    with open(d / "verdicts.jsonl", "w", encoding="utf-8") as fo:
        for k, o in occ.items():
            if k in got:
                fo.write(json.dumps({**o, **got[k]}, ensure_ascii=False) + "\n")
    miss = [k for k in occ if k not in got]
    kind = Counter(("不动" if v["new"] == "不动" else "拿不准" if v["new"] == "拿不准" else "换") for k, v in got.items() if k in occ)
    print(f"应有 {len(occ)} 处，收到 {len(occ) - len(miss)}，漏 {len(miss)}：{miss[:20]}；{dict(kind)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"build": build, "merge": merge, "build2": build2, "merge2": merge2}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))()
