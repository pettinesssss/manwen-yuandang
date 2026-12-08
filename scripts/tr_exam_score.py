"""满译汉考试算分（translation_flow.md 第 8 节）。

用法：python scripts/tr_exam_score.py          出成绩表 exam/report.md、report.html
      python scripts/tr_exam_score.py --style-result "v2_p170_A=4 ……"   记下制作人打的文风分，再跑一次不带参数的并进成绩表
      python scripts/tr_exam_score.py --style  出文风打分页 exam/style.html（4 页，版本打乱、不标是谁），对照表存 style_key.json
答案是广禄本的逐词汉字和汉译（exam/answer/）。分数都是粗算（Claude 定的算法）：
  逐词义命中：模型这个词的汉义和广禄本逐词汉字至少有一个实义字相同；带动词词尾的词另算一项。
  专名：模型报的专名音译和广禄本同一个词的汉字一样（去掉「的」）。
  字面相似度：白话和广禄本汉译的 chrF（按段：连续 3 页拼起来比，去掉标点）。
  漏译、红线、简体字：用 tr_check.py 的检查。
"""
import csv
import html
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_check as tk  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXAM = ROOT / "05_translation" / "exam"
FUNC = set("的了着著將把於于在之以而也呢嗎嘛啊呀吧是被和與及並且又就都們個者所其")
PUNCT = re.compile(r"[\s\W_a-zA-Z0-9]", re.U)
FUNC_S = set(tk.T2S.convert("".join(FUNC)))


# 宽算（Claude 定）：广禄本逐词汉字偏文言，模型照交代写白话，下面这些算同一个意思；表就这么多，报告里照列
SYN = [["將", "把"], ["於", "在", "對", "向", "給", "到", "朝"], ["自", "從", "由"], ["勿", "不要", "別", "莫"],
       ["何", "什麼", "甚麼", "啥", "怎"], ["不", "沒", "未", "無"], ["如是", "如此", "這樣", "這般", "那樣", "這麼"],
       ["衆", "大家", "諸", "多"], ["幼", "小"], ["處", "地方", "處所"], ["方", "邊", "側", "面"], ["偽", "假"],
       ["內", "裡", "裏"], ["曰", "說", "道", "講"], ["往", "去"], ["爾", "你"], ["吾", "我"], ["彼", "他", "那"],
       ["此", "這"], ["皆", "都", "全"], ["亦", "也"], ["乃", "就", "是"], ["欲", "要", "想"], ["與", "和", "跟", "同"]]
SKIP_TOK = {"be", "de", "i", "ni", "ci", "deri", "seme", "sere", "sehe"}  # 格助词和引语词：各家写法不一，不计逐词义


def content(s, wide=False):
    s = tk.T2S.convert(str(s))  # 先都转成简体比，衆/眾、於/于、裡/裏 这类异体字算同一个
    c = {ch for ch in s if "一" <= ch <= "鿿" and ch not in FUNC_S}
    c = c or {ch for ch in s if "一" <= ch <= "鿿"}
    if wide:
        for g in SYN_S:
            if any(w in s for w in g):
                c |= {ch for w in g for ch in w}
    return c


SYN_S = [[tk.T2S.convert(w) for w in g] for g in SYN]


def chrf(hyp, ref, n=6, beta=2):
    hyp, ref = PUNCT.sub("", tk.S2T.convert(hyp)), PUNCT.sub("", tk.S2T.convert(ref))
    ps, rs = [], []
    for k in range(1, n + 1):
        h = Counter(hyp[i:i + k] for i in range(len(hyp) - k + 1))
        r = Counter(ref[i:i + k] for i in range(len(ref) - k + 1))
        m = sum((h & r).values())
        if h and r:
            ps.append(m / sum(h.values()))
            rs.append(m / sum(r.values()))
    if not ps:
        return 0.0
    p, r = sum(ps) / len(ps), sum(rs) / len(rs)
    return 0.0 if p + r == 0 else 100 * (1 + beta ** 2) * p * r / (beta ** 2 * p + r)


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def score_page(who, key, card, ans, tr, glossary):
    a = [t["tok"] for t in card["tokens"]]
    gl = tr.get("gloss", []) if isinstance(tr.get("gloss"), list) else []
    b = [str(g.get("tok", "")).strip("*").lower() for g in gl]
    pairs = tk._aligned(a, b)
    hit = tot = vhit = vtot = strict = 0
    filled = 0
    for i, j in pairs:
        zh = str(gl[j].get("zh", "")).strip()
        filled += bool(zh)
        z = ans["gloss"][i]["z"]
        if not z or a[i] in SKIP_TOK:
            continue
        ok = bool(zh) and bool(content(zh, True) & content(z, True))
        strict += bool(zh) and bool(content(zh) & content(z))
        tot += 1
        hit += ok
        if any("end" in c["kinds"] for c in card["tokens"][i]["cands"]):
            vtot += 1
            vhit += ok
    nh = nt = 0
    for n in tr.get("names", []) if isinstance(tr.get("names"), list) else []:
        i = n.get("i")
        if isinstance(i, int) and 0 <= i < len(ans["gloss"]) and ans["gloss"][i]["z"]:
            nt += 1
            nh += tk.S2T.convert(str(n.get("zh", ""))).replace("的", "") == tk.S2T.convert(ans["gloss"][i]["z"]).replace("的", "")
    rep = tk.check(card, tr, glossary, {})
    kinds = Counter(p["type"] for p in rep["problems"])
    return {"who": who, "key": key, "words": len(a), "omit": len(a) - filled, "hit": hit, "tot": tot, "vhit": vhit,
            "vtot": vtot, "strict": strict, "nhit": nh, "ntot": nt, "red": kinds["红线"], "simp": kinds["简体字"],
            "wenyan": rep["wenyan_per100"], "baihua": str(tr.get("baihua", ""))}


def collect():
    exam = load(EXAM / "exam.json")
    glossary = load(tk.GLOSSARY / "gloss_glossary.json")
    rows = []
    for od in sorted((EXAM / "out").iterdir()):
        for g in exam:
            for key in g["keys"]:
                f = od / f"{key}.json"
                if f.exists():
                    rows.append(score_page(od.name, key, load(EXAM / "cards" / f"{key}.json"),
                                           load(EXAM / "answer" / f"{key}.json"), load(f), glossary))
    return exam, rows


def runlog():
    out = defaultdict(list)
    if (EXAM / "runlog.csv").exists():
        for r in csv.DictReader(open(EXAM / "runlog.csv", encoding="utf-8")):
            out[r["who"]].append(r)
    return out


def main():
    exam, rows = collect()
    rl = runlog()
    by = defaultdict(list)
    for r in rows:
        by[r["who"]].append(r)
    npages = sum(len(g["keys"]) for g in exam)
    head = ["配法", "交回页数", "逐词义命中（宽）", "逐词义命中（严）", "带词尾的词命中", "专名对上", "字面相似度", "漏译词", "红线", "简体字",
            "文言字/百字", "文风分", "每页用时", "每页花费", "交回不成 JSON"]
    sty = load(EXAM / "style_scores.json") if (EXAM / "style_scores.json").exists() else {}
    table = []
    for who, rs in sorted(by.items(), key=lambda kv: -sum(r["hit"] for r in kv[1]) / max(1, sum(r["tot"] for r in kv[1]))):
        s = lambda k: sum(r[k] for r in rs)  # noqa: E731
        segs = []
        for g in exam:
            got = {r["key"]: r for r in rs}
            if all(k in got for k in g["keys"]):
                segs.append(chrf("".join(got[k]["baihua"] for k in g["keys"]),
                                 "".join(load(EXAM / "answer" / f"{k}.json")["zh"] for k in g["keys"])))
        log = [x for x in rl.get(who, []) if x["status"] == "ok"]
        secs = sum(int(x["secs"]) for x in log) / max(1, len(log))
        yuan = sum(float(x["yuan"] or 0) for x in log)
        retry = sum(x["tries"] != "1" for x in rl.get(who, []))
        cost = f"{yuan / max(1, len(log)):.3f} 元" if yuan else "订阅额度"
        table.append([who, f"{len(rs)}/{npages}", f"{100 * s('hit') / max(1, s('tot')):.1f}%", f"{100 * s('strict') / max(1, s('tot')):.1f}%",
                      f"{100 * s('vhit') / max(1, s('vtot')):.1f}%",
                      f"{s('nhit')}/{s('ntot')}", f"{sum(segs) / len(segs):.1f}（{len(segs)} 段）" if segs else "—",
                      str(s("omit")), str(s("red")), str(s("simp")), f"{sum(r['wenyan'] for r in rs) / len(rs):.1f}",
                      f"{sum(sty[who]) / len(sty[who]):.2f}（{len(sty[who])} 段）" if who in sty else "—",
                      f"{secs:.0f} 秒", cost, str(retry)])
    md = ["# 满译汉考试成绩表", "",
          f"题：广禄本 {npages} 页（{'、'.join(g['theme'] + '：' + '、'.join(g['book_pages']) for g in exam)}）。", "",
          "| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(r) + " |" for r in table]
    md += ["", "逐词义命中只算实词（格助词 be、de、i、ni、ci、deri 和引语词 seme、sere、sehe 不算）；严：至少一个实义字相同（异体字算同一个）；"
           "宽：再把下面这些文言、白话的说法算同一个意思：" + "；".join("=".join(g) for g in SYN) + "。"]
    md += ["", "说明：逐词义命中、专名、字面相似度都拿广禄本当答案粗算，广禄本自己也是一家之言；字面相似度受措辞影响大，"
           "定组合主要看逐词义命中和漏译。GPT 的每周额度看 runlog.csv 的 weekly 列，Gemini 的跑前跑后查 agy /usage。", "",
           "## 每页", "", "| 配法 | 页 | 词 | 命中 | 漏译 | 红线 | 简体 |", "|---|---|---|---|---|---|---|"]
    md += [f"| {r['who']} | {r['key']} | {r['words']} | {r['hit']}/{r['tot']} | {r['omit']} | {r['red']} | {r['simp']} |"
           for r in sorted(rows, key=lambda r: (r["key"], r["who"]))]
    (EXAM / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    th = "".join(f"<th>{html.escape(h)}</th>" for h in head)
    trs = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in table)
    (EXAM / "report.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>满译汉考试成绩表</title><style>body{font-family:sans-serif;margin:20px}"
        "table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:4px 8px;text-align:right}td:first-child{text-align:left}"
        "</style>" + f"<h1>满译汉考试成绩表</h1><p>{html.escape(md[2])}</p><table><tr>{th}</tr>{trs}</table>"
        f"<p>{html.escape(md[len(table) + 7])}</p><p>{html.escape(md[len(table) + 9])}</p>", encoding="utf-8")
    print("\n".join(md[:len(table) + 6]))


def style():
    """每段取中间那页（4 页，Claude 定：原写 10 段，7 个版本读 70 篇太多），各家带卡的白话加广禄本汉译打乱标成 A、B、C……，制作人只看文风打 1–5 分。"""
    exam, rows = collect()
    by = defaultdict(dict)
    for r in rows:
        if not r["who"].endswith("-nocard"):
            by[r["key"]][r["who"]] = r["baihua"]
    keys = [g["keys"][len(g["keys"]) // 2] for g in exam]
    rnd = random.Random(20261130)
    secret, parts = {}, []
    for k in keys:
        vers = list(by[k].items()) + [("广禄本", load(EXAM / "answer" / f"{k}.json")["zh"])]
        rnd.shuffle(vers)
        secret[k] = {chr(65 + n): w for n, (w, _) in enumerate(vers)}
        items = "".join(
            f"<div class='v'><b>{chr(65 + n)}</b><p>{html.escape(t)}</p><div class='s'>"
            + "".join(f"<label><input type='radio' name='{k}_{chr(65 + n)}' value='{s}'>{s}</label>" for s in range(1, 6))
            + "</div></div>" for n, (_, t) in enumerate(vers))
        parts.append(f"<section><h2>第 {len(parts) + 1} 段</h2>{items}</section>")
    (EXAM / "style_key.json").write_text(json.dumps(secret, ensure_ascii=False, indent=1), encoding="utf-8")
    (EXAM / "style.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>满译汉文风打分</title><style>body{font-family:sans-serif;margin:20px;"
        "max-width:900px}.v{border:1px solid #ccc;padding:8px;margin:8px 0}.v p{line-height:1.7;margin:4px 0}"
        "label{margin-right:14px}textarea{width:100%;height:120px}</style>"
        "<h1>满译汉文风打分</h1><p>每段是同一页原档的几种译文，次序打乱，不标是谁译的。只看文风打分，不用管意思对不对：</p>"
        "<p>5 = 很像 17 世纪后金档案的口语、粗粝军事记录腔，白话、直说；1 = 文言、官修腔、现代腔或读不通。</p>"
        + "".join(parts) + "<p><button onclick='done()'>打完了，生成结果</button></p><textarea id='out'></textarea>"
        "<p>把框里的一行字复制发给 Claude 就行。</p><script>function done(){var o=[];"
        "document.querySelectorAll('input:checked').forEach(function(e){o.push(e.name+'='+e.value)});"
        "document.getElementById('out').value=o.join(' ')}</script>", encoding="utf-8")
    print(EXAM / "style.html", len(keys), "段")


def style_result(line):
    """制作人打分页生成的那行字（v2_p170_A=4 ……）→ 按对照表解开，存 style_scores.json：{配法: [各段分]}。"""
    secret, out = load(EXAM / "style_key.json"), defaultdict(list)
    for kv in line.split():
        key, v = kv.split("=")
        page, letter = key.rsplit("_", 1)
        out[secret[page][letter]].append(int(v))
    (EXAM / "style_scores.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for w, v in sorted(out.items(), key=lambda kv: -sum(kv[1]) / len(kv[1])):
        print(w, v, f"{sum(v) / len(v):.2f}")


if __name__ == "__main__":
    if "--style" in sys.argv:
        style()
    elif "--style-result" in sys.argv:
        style_result(" ".join(sys.argv[sys.argv.index("--style-result") + 1:]))
    else:
        main()
