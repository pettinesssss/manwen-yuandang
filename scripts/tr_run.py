"""正式翻译：一家（Gemini Hydrogen）带查词卡翻，过检查脚本，不过退回重做一次（translation_flow.md 第 5 节开头那条）。

用法：python scripts/tr_run.py --book huang [--pages v1_p040,...] [--workers 3]
      python scripts/tr_run.py --book 張字 [--pages p0573,...]       其余各册：底稿用段五的定稿转写（v2_1.md 10.6）
      python scripts/tr_run.py --book huang --report     只重出报告和阅读页
      python scripts/tr_run.py --book huang --recheck    检查脚本改了以后拿现成译文重查（不重翻），再出报告
      python scripts/tr_run.py --book huang --fix [--pages ...] [--workers 3]  退回照表改（只改 out/ 里已有且不过的页）
  --book huang：《荒字》= 广禄本第 1 册，去掉夹在里面的昃字叶（只有 B 字头叶码的页，第 2 册里有）。
  转写取广禄本三层的满文那层（05_translation/guanglu3/pages.jsonl），查词卡不带《2·满》和广禄本句对（4.4）。
  --book <册名>：04_diff_and_qa/verified_translit/ 里那一册，没认出来的页不翻；拿不准（U）的词后面标〔?〕，
  交代里列出另一遍识别的读法（不给乾隆本的读法，5.1）。查词卡带《2·满》（它出自荒字、昃字，别的册不怕照抄）。
输出在 05_translation/run/<book>/（不进 git）：
  input/  转写和上下文    cards/  查词卡    out/<页>.json  定稿    raw/  原样回答
  pages.jsonl  每页一行：检查过没过、重做没有、问题    runlog.csv  用时
  report.md  汇总    read.html  按书页排的白话和注释，给制作人读
做完的页跳过，断了重跑同一条接着做。
"""
import argparse
import csv
import html
import json
import msvcrt
import os
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tr_card as tc  # noqa: E402
import tr_check as tk  # noqa: E402
import tr_exam_pick as tp  # noqa: E402
import tr_exam_run as tr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
G3 = ROOT / "05_translation" / "guanglu3"
FIXES = G3 / "text_fixes.json"  # 底稿订正，只有要重翻的页；和重翻一起放上去，别单独放
MODEL = "gemini-4-hydrogen-medium"  # 制作人 2026-11-30 定只用 Hydrogen；换模型改这一行
VT = ROOT / "04_diff_and_qa" / "verified_translit"
GUANGLU = {"huang": 1, "ze": 2}
ORIG = {f.stem.split("_", 1)[1]: f for f in sorted(VT.glob("*_*.jsonl")) if f.stem.split("_", 1)[1] not in ("荒字", "昃字")}
BOOKS = {**GUANGLU, **ORIG}
NAME = {"huang": "荒字", "ze": "昃字", **{c: c for c in ORIG}}
DOUBT = "〔?〕"
MARKS_ORIG = """## 转写里的记号

这一页的转写是识别模型从原档图上认出来的，没有经人校过，个别词会认错。

* `[DEL: …]`：原档上涂掉了、但还认得出的字。逐词那层照样要标，白话里不译，可以在注释里提一句。
* `[INSERT: …]`：原档行间旁补的字，照正文译。
* `[UNCLEAR]`：看不清的字，跳过，不要猜着补。
* 词后的 `〔?〕`：识别拿不准的词。交代最后"拿不准的词"一节列了另一遍识别的读法；按上下文挑通的那种译，在 notes 里写明你挑了哪种。两种都不通的，列进 translit_doubts。
* `○`：原档里一条记事开头的圈。

"""
GLOSSARY = json.loads((tk.GLOSSARY / "gloss_glossary.json").read_text(encoding="utf-8"))
NAMES = tk.load_json(tk.GLOSSARY / "names.json", {})
lock = threading.Lock()


def is_word(w):
    """底稿里算词的：满文词，还有 GPT 把断开的半截词存成记号的（t〔?e〕）。叶码、○、(註一) 不算。"""
    return "m" in w or any("a" <= c <= "z" for c in w.get("mark", "").lower())


def apply_fixes(p, fixes):
    """底稿订正（tr_src_check.py 出的 text_fixes.json）：第 at 个词起的 n 个词换成 new；n 是 0 就插在它前面。叶码、记号不算词，留着。"""
    for x in sorted(fixes, key=lambda x: -x["at"]):
        spots = [(ln, i) for ln in p["lines"] for i, w in enumerate(ln) if is_word(w)]
        new = [{"m": w, "z": "", "p": ""} for w in x["new"]]
        if x["n"]:
            (ln, i), gone = spots[x["at"]], spots[x["at"] + 1:x["at"] + x["n"]]
            for l2, i2 in reversed(gone):
                del l2[i2]
            ln[i:i + 1] = new
        elif x["at"] < len(spots):
            ln, i = spots[x["at"]]
            ln[i:i] = new
        else:
            p["lines"][-1] += new
    return p


def alt_reading(why):
    """定稿里拿不准的说明 → 给翻译看的另一遍读法；乾隆本的读法去掉（5.1 不给乾隆本）。"""
    parts = [x for x in why.replace("；", "，").split("，") if x and not x.startswith("乾隆本") and not x.startswith("广禄本")]
    out = []
    for x in parts:
        if x.startswith("第三轮 "):
            w = x[4:]
            out.append("另一遍识别没有这个词" if w == "没有" else f"另一遍识别作 {w}")
        elif x in ("涂掉的字", "只有第三轮标了涂掉", "只有第三轮有这处涂掉的字"):
            out.append("另一遍识别认成涂掉的字" if x != "涂掉的字" else "涂掉的字")
    return "，".join(dict.fromkeys(out)) or "两遍识别不一样"


def orig_pages(book):
    """其余各册：定稿转写一页一条，拿不准的词后面标〔?〕，另记一张拿不准的词表。"""
    pages = []
    for r in map(json.loads, ORIG[book].read_text(encoding="utf-8").splitlines()):
        if r["unread"]:
            continue
        text, doubts = r["text"], []
        for a, b, t, why in sorted(r["spans"], reverse=True):
            if t == "U":
                text = text[:b] + DOUBT + text[b:]
                doubts.append(f"{r['text'][a:b]}：{alt_reading(why)}")
        pages.append({"key": f"p{r['page']:04d}", "vol": r["vol"], "book_page": r["page"], "where": f"1969 年版第 {r['page']} 页",
                      "lines": [[{"m": w, "z": "", "p": ""} for w in text.split()]], "doubts": doubts[::-1]})
    return pages


def book_pages(book, fixed=True):
    if book in ORIG:
        return orig_pages(book)
    v = GUANGLU[book]
    pages = [json.loads(ln) for ln in (G3 / "pages.jsonl").read_text(encoding="utf-8").splitlines()]
    pages = [p for p in pages if p["vol"] == v]
    if book == "huang":  # 第 1 册里夹的昃字叶：整页叶码都带 B 的不翻（第 2 册翻）；半页的照翻
        leaves = lambda p: [w["leaf"] for ln in p["lines"] for w in ln if "leaf" in w]  # noqa: E731
        pages = [p for p in pages if not (leaves(p) and all(x.startswith("B") for x in leaves(p)))]
    if fixed and FIXES.exists():
        fx = json.loads(FIXES.read_text(encoding="utf-8"))
        pages = [apply_fixes(p, fx.get(p["key"], [])) for p in pages]
    return [dict(p, where=f"书第 {p['book_page']} 页") for p in pages]


def prepare(book, pages):
    d = ROOT / "05_translation" / "run" / book
    (d / "input").mkdir(parents=True, exist_ok=True)
    texts = [tp.page_text(p)[0] for p in pages]
    todo = []
    for k, p in enumerate(pages):
        f = d / "input" / f"{p['key']}.txt"
        if not f.exists():
            gap = lambda i, j: book in ORIG and pages[j]["book_page"] - pages[i]["book_page"] != 1  # 中间有没认出来的页，就不给上下文
            prev = tp.sentences_of(texts[k - 1])[-2:] if k > 0 and not gap(k - 1, k) else []
            nxt = tp.sentences_of(texts[k + 1])[:2] if k + 1 < len(pages) and not gap(k, k + 1) else []
            f.write_text(texts[k] + "\n", encoding="utf-8")
            if p.get("doubts"):
                (d / "input" / f"{p['key']}.doubts.txt").write_text("\n".join(p["doubts"]) + "\n", encoding="utf-8")
            (d / "input" / f"{p['key']}.ctx.txt").write_text(
                "【上一页末尾】\n" + (" ".join(prev) or "（无）") + "\n\n【下一页开头】\n" + (" ".join(nxt) or "（无）") + "\n",
                encoding="utf-8")
        if not (d / "cards" / f"{p['key']}.json").exists():
            todo.append(str(f))
    if todo:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "tr_card.py"), *todo, *(["--no-man"] if book in GUANGLU else []), "--out", str(d / "cards")],
                       check=True)
    return d


def _names_section(text):
    seen, items = set(), []
    for tok, _ in tc.read_page(text):
        if tok in NAMES and tok not in seen:
            seen.add(tok)
            items.append(f"{tok} → {NAMES[tok]}")
    if not items:
        return ""
    return ("\n## 专名表（照表写）\n\n"
            "在 names 里报下面这些专名时照表写汉字，白话里也要出现这个写法：\n\n"
            + "\n".join(items) + "\n")


def build_prompt(d, key):
    tpl = (ROOT / "05_translation" / "prompt_tr.md").read_text(encoding="utf-8")
    text = (d / "input" / f"{key}.txt").read_text(encoding="utf-8").strip()
    doubts = d / "input" / f"{key}.doubts.txt"
    extra = ""
    if d.name in ORIG:
        a, b = tpl.index("## 转写里的记号"), tpl.index("## 文风")
        tpl = tpl[:a] + MARKS_ORIG + tpl[b:]
        if doubts.exists():
            extra = ("\n## 拿不准的词\n\n转写里标了 〔?〕 的词，按出现的次序，每行是这个词和另一遍识别的读法：\n\n"
                     + "\n".join(f"* {x}" for x in doubts.read_text(encoding="utf-8").splitlines() if x) + "\n")
    ql = d / "input" / f"{key}.ql.txt"  # 重翻时补的乾隆本同一处写法（tr_ginjeo_ql.py 查的，2026-12-07）
    if ql.exists():
        extra += ("\n## 乾隆本对照\n\n乾隆朝重抄的《满文老档》同一句里，下面这些词写法不同，供你判断词义（只作参考，照原档译）：\n\n"
                  + "\n".join(f"* {x}" for x in ql.read_text(encoding="utf-8").splitlines() if x) + "\n")
    for a, b in {"{CARD_RULE}": tr.CARD_RULE, "{SENSE_RULE}": tr.SENSE_RULE, "{PAGE}": key,
                 "{REDLINE}": tk.redline_rule(GLOSSARY),
                 "{TEXT}": text,
                 "{CTX}": (d / "input" / f"{key}.ctx.txt").read_text(encoding="utf-8").strip(),
                 "{CARD}": extra + _names_section(text) + "\n## 查词卡\n\n" + (d / "cards" / f"{key}.md").read_text(encoding="utf-8")}.items():
        tpl = tpl.replace(a, b)
    return tpl


def _write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def build_fix_prompt(d, key, old_text, rep):
    bad = "\n".join(f"* {p['type']}：{p['msg']}" for p in rep["problems"] if p["fail"])
    return (build_prompt(d, key).rstrip()
            + "\n\n## 这一页现在的译文\n\n" + old_text.strip()
            + "\n\n## 没过自动检查的问题\n\n" + bad
            + "\n\n照查词卡和专名表把这些问题改好，别的地方不要动，把整页 JSON 重交一遍")


def ask(d, key, prompt, step, stop):
    if stop.is_set():
        return None
    js, meta, t0 = None, {}, time.time()
    for n in (1, 2):  # 交回的不是 JSON 再要一次
        if stop.is_set():
            break
        with tempfile.TemporaryDirectory() as td:
            try:
                text, meta = tr.call_agy(MODEL, prompt, Path(td))
            except Exception as e:  # noqa: BLE001  超时等：记下来，重跑补
                text, meta = "", {"note": f"{type(e).__name__}: {e}"[:200]}
        (d / "raw").mkdir(exist_ok=True)
        (d / "raw" / f"{key}.{step}{n}.txt").write_text(text, encoding="utf-8")
        if meta.get("note") == "429":
            stop.set()
            js = None
            break
        js = tr.extract_json(text)
        if js is not None:
            break
    with lock:
        f = d / "runlog.csv"
        new = not f.exists()
        with open(f, "a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["page", "step", "status", "secs", "note", "time"])
            w.writerow([key, step, "ok" if js is not None else "fail", int(time.time() - t0), meta.get("note", ""),
                        time.strftime("%Y-%m-%d %H:%M:%S")])
    return js


@contextmanager
def page_lock(d, key):
    """一页一把锁：两路（两个命令窗口）跑到同一页，后到的跳过，免得重复交、重复花额度（2026-12-01 加）。
    锁跟着进程走，进程退出或被停，Windows 自动放开，不留死锁。"""
    (d / "lock").mkdir(exist_ok=True)
    fh = open(d / "lock" / f"{key}.lock", "w")
    try:
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fh.close()
        yield False
        return
    try:
        yield True
    finally:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        fh.close()


def run_page(d, key, stop):
    if (d / "out" / f"{key}.json").exists() or stop.is_set():
        return
    with page_lock(d, key) as mine:
        if not mine:
            print(f"{key} 别的一路正在翻，跳过", flush=True)
            return
        _run_page(d, key, stop)


def _run_page(d, key, stop):
    out = d / "out" / f"{key}.json"
    if out.exists() or stop.is_set():  # 拿到锁后再看一次：等锁的工夫别的一路可能已经翻完
        return
    card = json.loads((d / "cards" / f"{key}.json").read_text(encoding="utf-8"))
    prompt = build_prompt(d, key)
    first = ask(d, key, prompt, "tr", stop)
    if first is None:
        print(f"{key} 没交回", flush=True)
        return
    rep = tk.check(card, first, GLOSSARY, NAMES)
    final, retried, rep1 = first, False, rep
    if not rep["pass"]:
        bad = "\n".join(f"* {p['type']}：{p['msg']}" for p in rep["problems"] if p["fail"])
        second = ask(d, key, prompt + "\n\n## 上次交回的这一页没过自动检查\n\n问题如下，请改好后把整页 JSON 重交一遍：\n\n" + bad,
                     "retry", stop)
        if second is not None:
            rep2 = tk.check(card, second, GLOSSARY, NAMES)
            # 重做的不比第一次少问题才用（重做偶尔会把别处弄坏，Claude 定）
            if sum(p["fail"] for p in rep2["problems"]) <= sum(p["fail"] for p in rep["problems"]):
                final, rep = second, rep2
            retried = True
    (d / "out").mkdir(exist_ok=True)
    out.write_text(json.dumps(final, ensure_ascii=False, indent=1), encoding="utf-8")
    with lock:
        with open(d / "pages.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "pass": rep["pass"], "retried": retried, "first_fails": sum(p["fail"] for p in rep1["problems"]),
                                "problems": rep["problems"], "wenyan": rep["wenyan_per100"]}, ensure_ascii=False) + "\n")
    print(f"{key} {'过' if rep['pass'] else '不过'}{'（重做过）' if retried else ''}", flush=True)


def fix_page(d, key, stop):
    if not (d / "out" / f"{key}.json").exists() or stop.is_set():
        return
    with page_lock(d, key) as mine:
        if not mine:
            print(f"{key} 别的一路正在改，跳过", flush=True)
            return
        _fix_page(d, key, stop)


def _fix_page(d, key, stop):
    out = d / "out" / f"{key}.json"
    if not out.exists() or stop.is_set():
        return
    old_text = out.read_text(encoding="utf-8")
    old_tr = json.loads(old_text)
    card = json.loads((d / "cards" / f"{key}.json").read_text(encoding="utf-8"))
    old_rep = tk.check(card, old_tr, GLOSSARY, NAMES)
    if old_rep["pass"]:
        return
    old_fails = sum(p["fail"] for p in old_rep["problems"])
    prompt = build_fix_prompt(d, key, old_text, old_rep)
    new_tr = ask(d, key, prompt, "fix", stop)
    if new_tr is None:
        print(f"{key} 没交回（旧 {old_fails}）", flush=True)
        return
    new_rep = tk.check(card, new_tr, GLOSSARY, NAMES)
    new_fails = sum(p["fail"] for p in new_rep["problems"])
    accepted = new_fails < old_fails
    if accepted:
        before = d / "before_fix" / f"{key}.json"
        if not before.exists():
            _write_atomic(before, old_text)
        _write_atomic(out, json.dumps(new_tr, ensure_ascii=False, indent=1))
        with lock:
            with open(d / "pages.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"key": key, "pass": new_rep["pass"], "retried": False, "first_fails": old_fails,
                                    "problems": new_rep["problems"], "wenyan": new_rep["wenyan_per100"], "fix": True},
                                   ensure_ascii=False) + "\n")
    print(f"{key} {'收' if accepted else '不收'}（旧 {old_fails} → 新 {new_fails}）", flush=True)


def report(book, pages):
    d = ROOT / "05_translation" / "run" / book
    info = {}
    if (d / "pages.jsonl").exists():
        for ln in (d / "pages.jsonl").read_text(encoding="utf-8").splitlines():
            x = json.loads(ln)
            info[x["key"]] = x  # 重跑的以后一行为准
    done = [p for p in pages if (d / "out" / f"{p['key']}.json").exists()]
    kinds = {}
    for x in info.values():
        for p in x["problems"]:
            if p["fail"]:
                kinds[p["type"]] = kinds.get(p["type"], 0) + 1
    L = [f"# 正式翻译：《{NAME[book]}》", "", f"* 模型：{MODEL}，带查词卡", f"* 做完 {len(done)}/{len(pages)} 页；检查过 "
         f"{sum(x['pass'] for x in info.values())} 页，不过 {sum(not x['pass'] for x in info.values())} 页；退回重做过 "
         f"{sum(x['retried'] for x in info.values())} 页",
         "* 不过的问题（条数）：" + ("，".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])) or "无"), "",
         "## 检查不过的页", ""]
    for p in done:
        x = info.get(p["key"])
        if x and not x["pass"]:
            L += [f"### {p['key']}（{p['where']}）", ""] + [f"* {q['type']}：{q['msg']}" for q in x["problems"] if q["fail"]] + [""]
    (d / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    parts = [f"<!doctype html><meta charset='utf-8'><title>{book} 白话译文</title><style>body{{font-family:sans-serif;max-width:860px;"
             "margin:20px auto;line-height:1.8;background:#faf9f6}h2{font-size:16px;color:#555;border-top:1px solid #ccc;padding-top:10px}"
             ".n{font-size:13px;color:#666}.bad{color:#b00;font-size:13px}</style>",
             f"<h1>《{NAME[book]}》白话译文（Hydrogen 初译，未经人工审）</h1><p>按{'广禄本书页' if book in GUANGLU else '1969 年版页码'}排。灰字是模型自己写的注释（拿不准的读法）；"
             "红字是检查脚本报的问题。</p>"]
    for p in done:
        tr_ = json.loads((d / "out" / f"{p['key']}.json").read_text(encoding="utf-8"))
        x = info.get(p["key"], {})
        notes = "".join(f"<li>{html.escape('、'.join(map(str, n.get('readings', []))))}：{html.escape(str(n.get('why', '')))}</li>"
                        for n in tr_.get("notes", []) if isinstance(n, dict))
        bad = "".join(f"<li>{html.escape(q['msg'])}</li>" for q in x.get("problems", []) if q["fail"])
        parts.append(f"<h2>{p['where']}</h2><p>{html.escape(str(tr_.get('baihua', '')))}</p>"
                     + (f"<ul class='n'>{notes}</ul>" if notes else "") + (f"<ul class='bad'>{bad}</ul>" if bad else ""))
    (d / "read.html").write_text("\n".join(parts), encoding="utf-8")
    print("\n".join(L[:5]))


def recheck(book):
    """检查脚本改了以后，拿现成译文重查一遍（不重翻），pages.jsonl 里每页追加一行新结果（后一行为准）。"""
    d = ROOT / "05_translation" / "run" / book
    old = {}
    for ln in (d / "pages.jsonl").read_text(encoding="utf-8").splitlines():
        x = json.loads(ln)
        old[x["key"]] = x
    with open(d / "pages.jsonl", "a", encoding="utf-8") as f:
        for key, x in old.items():
            card = json.loads((d / "cards" / f"{key}.json").read_text(encoding="utf-8"))
            rep = tk.check(card, json.loads((d / "out" / f"{key}.json").read_text(encoding="utf-8")), GLOSSARY, NAMES)
            f.write(json.dumps({**x, "pass": rep["pass"], "problems": rep["problems"], "wenyan": rep["wenyan_per100"],
                                "rechecked": True}, ensure_ascii=False) + chr(10))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True, choices=BOOKS)
    ap.add_argument("--pages", default="")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--recheck", action="store_true")
    ap.add_argument("--fix", action="store_true")
    a = ap.parse_args()
    pages = book_pages(a.book)
    if a.recheck:
        recheck(a.book)
        return report(a.book, pages)
    if a.report:
        return report(a.book, pages)
    if a.fix:
        d = ROOT / "05_translation" / "run" / a.book
        keys = a.pages.split(",") if a.pages else [p["key"] for p in pages]
        stop = threading.Event()
        with ThreadPoolExecutor(a.workers) as ex:
            list(ex.map(lambda k: fix_page(d, k, stop), keys))
        if stop.is_set():
            print("Gemini 额度用完了（429），等恢复后重跑同一条接着做")
        return report(a.book, pages)
    d = prepare(a.book, pages)
    keys = a.pages.split(",") if a.pages else [p["key"] for p in pages]
    stop = threading.Event()
    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(lambda k: run_page(d, k, stop), keys))
    if stop.is_set():
        print("Gemini 额度用完了（429），等恢复后重跑同一条接着做")
    report(a.book, pages)


if __name__ == "__main__":
    main()
