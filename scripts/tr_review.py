"""两家初译之后的检查退回、比对、互审、定稿（translation_flow.md 5.2–5.5），先在考试题上跑（第 8 节第二轮）。

用法：python scripts/tr_review.py [--pages v1_p040,...]
  两家固定为 Hydrogen（甲家，白话用它的）和 DeepSeek 开思考（乙家），制作人 2026-11-30 定。初译取考试第一轮的
  exam/out/hydrogen/、exam/out/ds-low/。各步结果存 exam/r2/，定稿存 exam/out/r2-两家/<页>.json，算分脚本会一起算。
  每步做完就存盘，断了重跑同一条接着做。
步骤：
  1. 5.2 检查：不过的退回原模型重做一次（附上检查报告）；第二次还不过就用第二次的，问题记下来。
  2. 5.3 比对：逐词比义项编号，对不上的出分歧卡。
  3. 5.4 互审：一页的分歧卡打包，两家各审一次；读法标甲、乙，次序随机，不说是谁写的；只许选甲、乙、都通、都不对。
     两家选同一个就定；不然算存疑，用白话那家（Hydrogen）的读法，注释里写"一作"（Claude 定）。
  4. 5.5 定稿：逐词那层改过的，让 Hydrogen 照定下的逐词义改写白话，再跑一遍 5.2 检查。
"""
import argparse
import csv
import json
import random
import re
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_check as tk  # noqa: E402
import tr_exam_run as tr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXAM = ROOT / "05_translation" / "exam"
R2 = EXAM / "r2"
FAM = {"hydrogen": tr.WHO["hydrogen"], "ds-low": tr.WHO["ds-low"]}
BASE = "hydrogen"  # 白话那家；存疑时用它的读法
FINAL = EXAM / "out" / "r2-两家"
lock = threading.Lock()
GLOSSARY = json.loads((tk.GLOSSARY / "gloss_glossary.json").read_text(encoding="utf-8"))


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def save(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def call(who, prompt, step, key):
    """交给一家，要回一个 JSON；不成 JSON 再要一次。记一行到 runlog.csv。"""
    kind, cfg = FAM[who]
    for old in sorted((R2 / "raw").glob(f"{step}_{who}_{key}_*.txt")):  # 上次断在后面的步骤：已经交回的不再花钱要
        js = tr.extract_json(old.read_text(encoding="utf-8"))
        if js is not None:
            return js
    js, meta, tries, t0 = None, {}, 0, time.time()
    for tries in (1, 2):
        try:
            with tempfile.TemporaryDirectory() as td:
                text, meta = {"deepseek": tr.call_deepseek, "agy": tr.call_agy}[kind](cfg, prompt, Path(td))
        except Exception as e:  # noqa: BLE001  网络、超时：记下来，重跑补
            text, meta = "", {"note": f"{type(e).__name__}: {e}"[:200]}
        (R2 / "raw").mkdir(parents=True, exist_ok=True)
        (R2 / "raw" / f"{step}_{who}_{key}_{tries}.txt").write_text(text, encoding="utf-8")
        js = tr.extract_json(text)
        if js is not None or meta.get("note") == "429":
            break
    with lock:
        with open(tr.RUNLOG, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([f"r2-{step}-{who}", key, "ok" if js is not None else "fail", tries, int(time.time() - t0),
                                    meta.get("tok_in", ""), meta.get("tok_out", ""), meta.get("yuan", ""), "",
                                    meta.get("note", ""), time.strftime("%Y-%m-%d %H:%M:%S")])
    print(f"{step} {who} {key} {'ok' if js is not None else 'FAIL'} {int(time.time() - t0)}s", flush=True)
    return js


# ---------- 1. 检查退回 ----------

def checked(who, key, card):
    out = R2 / "init" / who / f"{key}.json"
    if out.exists():
        return load(out)
    first = load(EXAM / "out" / who / f"{key}.json")
    rep = tk.check(card, first, GLOSSARY, {})
    res = {"tr": first, "retried": False, "pass": rep["pass"], "problems": rep["problems"]}
    if not rep["pass"]:
        bad = "\n".join(f"* {p['type']}：{p['msg']}" for p in rep["problems"] if p["fail"])
        prompt = (tr.build_prompt(key, False) + "\n\n## 上次交回的这一页没过自动检查\n\n问题如下，请改好后把整页 JSON 重交一遍：\n\n" + bad)
        second = call(who, prompt, "retry", key)
        if second is not None:
            rep2 = tk.check(card, second, GLOSSARY, {})
            res = {"tr": second, "retried": True, "pass": rep2["pass"], "problems": rep2["problems"],
                   "first_problems": rep["problems"]}
    save(out, res)
    return res


# ---------- 2. 比对 ----------

def aligned(card, tr_):
    a = [t["tok"] for t in card["tokens"]]
    gl = tr_.get("gloss", [])
    b = [str(g.get("tok", "")).strip("*").lower() for g in gl]
    return {i: gl[j] for i, j in tk._aligned(a, b)}


def reading(g):
    return {k: str(g.get(k, "")) for k in ("split", "sense", "zh", "gram")} if g else {"split": "", "sense": "", "zh": "（没译）", "gram": ""}


def disagreements(card, A, B):
    out = []
    for t in card["tokens"]:
        i = t["i"]
        x, y = A.get(i), B.get(i)
        if x is None or y is None or str(x.get("sense", "")) != str(y.get("sense", "")):
            out.append(i)
    return out


# ---------- 3. 互审 ----------

def entries_for(card, i, sids):
    heads = {c["head"] for c in card["tokens"][i]["cands"]}
    heads |= {p["head"] for p in card["phrases"] if p["span"][0] <= i <= p["span"][1]}
    L = []
    for w in card["words"]:
        if w["head"] in heads or any(s["id"] in sids for s in w["senses"]):
            for s in w["senses"]:
                ex = f"　例：{s['examples'][0]['mnc']} ／ {s['examples'][0]['zh']}" if s.get("examples") else ""
                L.append(f"  * `{s['id']}` {s['def']}{ex}")
    L += [f"  * `{s['id']}` {s['desc']}" for s in card["suffixes"] if s["id"] in sids]
    return L


def review_prompt(key, card, items):
    toks = [t["tok"] for t in card["tokens"]]
    L = ["你是满文翻译审校。下面是清太祖时期一页老满文档案（拉丁转写），两位译者逐词标义时有些词对不上。"
         "每张卡给出这个词的上下文、两种读法（甲、乙，次序随机，不说是谁写的）和查词卡里的相关词条。只依据这些材料判断，不要读别的文件，不要上网。",
         "", "每张卡只许选一种：", "* `甲`：甲对；", "* `乙`：乙对；", "* `都通`：两种都讲得通；",
         "* `都不对`：两种都不对，在 alt 里另写一种（sense 写词条编号，查不到写\"词典外\"，zh 写汉义），并说理由。", "",
         "只输出一个 JSON 对象，不要别的文字，不要 ``` 代码块：",
         '{"votes": [{"id": 卡号, "pick": "甲/乙/都通/都不对", "why": "一两句理由", "alt": {"sense": "", "zh": ""}}]}',
         "每张卡都要有一条，alt 只在选\"都不对\"时填。", "", f"## 这一页的转写（{key}）", "",
         (EXAM / "input" / f"{key}.txt").read_text(encoding="utf-8").strip(), "", "## 分歧卡", ""]
    for it in items:
        i = it["i"]
        ctx = toks[max(0, i - 8):i] + [f"【{toks[i]}】"] + toks[i + 1:i + 9]
        L += [f"### 卡 {it['id']}：第 {i + 1} 词 {toks[i]}", "", "上下文：" + " ".join(ctx), ""]
        for lab in ("甲", "乙"):
            r = it[lab]
            # 不给词尾说明、汉义统一转正体：两家写法的习惯一眼能认出是谁（Claude 定）
            L.append(f"* {lab}：切法 {r['split'] or '—'}，义项 `{r['sense'] or '—'}`，汉义「{tk.S2T.convert(r['zh'])}」")
        L += ["", "相关词条："] + (entries_for(card, i, {it["甲"]["sense"], it["乙"]["sense"]}) or ["  * （卡里没有）"]) + [""]
    return "\n".join(L)


def decide(items, votes):
    """两家选同一个就定（都通算"审"）；不然存疑。返回每张卡的结果。"""
    out = []
    for it in items:
        v = {w: votes[w].get(it["id"], {}) for w in votes}
        picks = {w: x.get("pick", "") for w, x in v.items()}
        same = len(set(picks.values())) == 1 and "" not in picks.values()
        p = next(iter(picks.values())) if same else ""
        if same and p in ("甲", "乙"):
            res = {"how": "互审定", "use": it["who"][p]}
        elif same and p == "都通":
            res = {"how": "都通", "use": BASE}
        else:
            res = {"how": "存疑", "use": BASE}
        own = {w: (picks[w] in ("甲", "乙") and it["who"][picks[w]] == w) if picks[w] in ("甲", "乙") else None for w in picks}
        out.append({**it, "picks": picks, "why": {w: x.get("why", "") for w, x in v.items()},
                    "alt": {w: x.get("alt") for w, x in v.items() if x.get("pick") == "都不对"}, "own": own, **res})
    return out


def card_id(x):
    """卡号：模型有时写成「卡 1」。"""
    m = re.search(r"\d+", str(x))
    return int(m.group(0)) if m else 0


# ---------- 4. 定稿 ----------

def rewrite_prompt(key, card, gloss, old_baihua, changed):
    L = ["下面是清太祖时期一页老满文档案的拉丁转写和定下来的逐词义。你先前译过这一页，后来审校改了几个词的读法（标了 ★）。"
         "请照定下的逐词义改写白话译文：只改受这几个词影响的地方，其余照你原来的白话不动。文风照旧：17 世纪后金档案的口语腔调，"
         "粗粝的军事记录色彩，照满文原话直说，白话不用文言，正体字。不要读别的文件，不要上网。", "",
         '只输出一个 JSON 对象：{"baihua": "改好的白话"}，不要别的文字。', "", f"## 转写（{key}）", "",
         (EXAM / "input" / f"{key}.txt").read_text(encoding="utf-8").strip(), "", "## 定下的逐词义", ""]
    L += [f"{'★' if g['i'] in changed else ''}{g['i']}. {g['tok']}：{g.get('zh', '')}" for g in gloss]
    L += ["", "## 你原来的白话", "", old_baihua]
    return "\n".join(L)


def run_page(key):
    out = FINAL / f"{key}.json"
    if out.exists():
        return
    card = load(EXAM / "cards" / f"{key}.json")
    with ThreadPoolExecutor(2) as ex:
        init = dict(zip(FAM, ex.map(lambda w: checked(w, key, card), FAM)))
    A, B = aligned(card, init[BASE]["tr"]), aligned(card, init["ds-low"]["tr"])
    dis = disagreements(card, A, B)
    rnd = random.Random(f"{key}-r2")
    items = []
    for n, i in enumerate(dis, 1):
        order = ["hydrogen", "ds-low"]
        rnd.shuffle(order)
        items.append({"id": n, "i": i, "tok": card["tokens"][i]["tok"], "who": {"甲": order[0], "乙": order[1]},
                      "甲": reading((A if order[0] == BASE else B).get(i)), "乙": reading((A if order[1] == BASE else B).get(i))})
    vf = R2 / "votes" / f"{key}.json"
    if vf.exists():
        votes = load(vf)
    else:
        prompt = review_prompt(key, card, items)
        votes = {}
        if items:
            with ThreadPoolExecutor(2) as ex:
                got = dict(zip(FAM, ex.map(lambda w: call(w, prompt, "review", key), FAM)))
            for w, js in got.items():
                votes[w] = {card_id(v.get("id")): v for v in (js or {}).get("votes", []) if isinstance(v, dict)}
        save(vf, {w: {str(k): v for k, v in d.items()} for w, d in votes.items()})
    votes = {w: {int(k): v for k, v in d.items()} for w, d in votes.items()}
    res = decide(items, votes) if items else []
    # 定稿：以 Hydrogen 的逐词为底，互审定成乙家读法的词换成乙家的
    base_gl = init[BASE]["tr"].get("gloss", [])
    final = [dict(A[t["i"]]) if t["i"] in A else {"i": t["i"], "tok": t["tok"], "zh": "", "sense": ""} for t in card["tokens"]]
    for g, t in zip(final, card["tokens"]):
        g["i"] = t["i"]
    changed = set()
    for r in res:
        if r["use"] != BASE and r["i"] in B:
            final[r["i"]] = {**B[r["i"]], "i": r["i"]}
            changed.add(r["i"])
    notes = list(init[BASE]["tr"].get("notes", []))
    for r in res:
        if r["how"] in ("存疑", "都通"):
            other = r["甲"] if r["who"]["甲"] != BASE else r["乙"]
            notes.append({"span": [r["i"], r["i"]], "readings": [final[r["i"]].get("zh", ""), other["zh"]],
                          "why": f"一作「{other['zh']}」（{r['how']}）"})
    baihua = init[BASE]["tr"].get("baihua", "")
    if changed:
        js = call(BASE, rewrite_prompt(key, card, final, baihua, changed), "rewrite", key)
        baihua = (js or {}).get("baihua", baihua)
    tr_final = {"page": key, "gloss": final, "baihua": baihua, "notes": notes,
                "translit_doubts": init[BASE]["tr"].get("translit_doubts", []), "names": init[BASE]["tr"].get("names", [])}
    rep = tk.check(card, tr_final, GLOSSARY, {})
    tier = "同" if not res else ("疑" if any(r["how"] == "存疑" for r in res) else "审")
    save(R2 / "pages" / f"{key}.json", {"key": key, "tier": tier, "disagree": len(res), "changed": sorted(changed),
                                        "init": {w: {k: v for k, v in x.items() if k != "tr"} for w, x in init.items()},
                                        "cards": res, "final_check": rep})
    save(out, tr_final)
    print(f"{key}: 分歧 {len(res)}，换成乙家 {len(changed)}，存疑 {sum(r['how'] == '存疑' for r in res)}，"
          f"定稿检查 {'过' if rep['pass'] else '不过'}", flush=True)


def summary():
    pages = [load(p) for p in sorted((R2 / "pages").glob("*.json"))]
    if not pages:
        return
    cards = [c for p in pages for c in p["cards"]]
    hows = {h: sum(c["how"] == h for c in cards) for h in ("互审定", "都通", "存疑")}
    L = ["# 第二轮：两家互审", "", f"* {len(pages)} 页，分歧 {len(cards)} 处：{'，'.join(f'{k} {v}' for k, v in hows.items())}",
         f"* 换成乙家（DeepSeek）读法的 {sum(len(p['changed']) for p in pages)} 处",
         f"* 页的档次：{'，'.join(f'{t} {sum(p['tier'] == t for p in pages)} 页' for t in ('同', '审', '疑'))}",
         f"* 检查退回重做：" + "，".join(f"{w} {sum(p['init'][w]['retried'] for p in pages)} 页（重做后还不过 "
                                       f"{sum(p['init'][w]['retried'] and not p['init'][w]['pass'] for p in pages)}）" for w in FAM),
         f"* 定稿检查不过的页：{sum(not p['final_check']['pass'] for p in pages)}"]
    for w in FAM:
        own = [c["own"][w] for c in cards if c["own"].get(w) is not None]
        L.append(f"* {w} 在选了甲或乙的卡里选自己那份的比例：{100 * sum(own) / max(1, len(own)):.0f}%（{len(own)} 张）")
        L.append(f"* {w} 各选项：" + "，".join(f"{k} {sum(c['picks'].get(w) == k for c in cards)}" for k in ("甲", "乙", "都通", "都不对", "")))
    (R2 / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", default="")
    a = ap.parse_args()
    keys = a.pages.split(",") if a.pages else [k for g in load(EXAM / "exam.json") for k in g["keys"]]
    if tr.peak_now():
        sys.exit("现在是 DeepSeek 高峰时段（价钱翻倍），不发；空闲时段再跑")
    with ThreadPoolExecutor(2) as ex:  # 两页同时做，每页里两家同时
        list(ex.map(run_page, keys))
    summary()


if __name__ == "__main__":
    main()
