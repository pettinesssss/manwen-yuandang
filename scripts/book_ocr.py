"""本机 LM Studio 认全书：照台账一页一页认，空白页跳过，认完一页追加写一行，断了重跑接着认。

用法（要先加载模型、开着服务；平时用 02_train/run_book_ocr.sh 经显卡排队跑）：
  uv run python scripts/book_ocr.py <模型名> <输出目录> --vol 3            认第 3 册
  uv run python scripts/book_ocr.py <模型名> <输出目录> --sample 2         每册原档按间隔抽 2 页（试水）
  uv run python scripts/book_ocr.py <模型名> <输出目录> --pages 73,74      只认这几页（1969 版页码）；页多时写进文件，给 --pages 文件路径（别在前面加 @，Git Bash 会把它展开）
  另有 --workers N（同时发几页，2026-12-02 实测 4 页会整体卡住，别用）、--hours 8-22（只在这个钟点内认，到点停下、退出码 5）、
  --yield 分钟（先认满这么久，之后每认一页看一眼显卡排队，有别人在等就停下、退出码 6；平时由 book_idle.py 带上）。

  走另一台电脑的显卡（和本机同时认也行，她那边从后往前，每页开认前看对方认过没有）：
  python ~/.gpu/her_gpu.py -- uv run python scripts/book_ocr.py r4-2@4080 <输出目录> --pages 页码文件.txt --workers 2 --hours 0-24

每册写一个 vNN.jsonl（她那边认的写 vNN_her.jsonl），一行一页：page vol ce image text finish tokens seconds model。
finish=length 是写到上限被截断的（多半陷进重复），留着，比对时标出来。指令和训练用的那条一字不差。
"""
import argparse
import csv
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import val_lms  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "01_data_prep/manifest.csv"
MAX_TOKENS = 2000  # 广禄本最长一面约 410 词元；真原档有的页更密，放宽到约五倍（Claude 定）


def load_manifest(path=MANIFEST):
    return [r for r in csv.DictReader(open(path, encoding="utf-8-sig")) if r["file"] and r["blank"] == "0"]


def load_results(out):
    """{页码: 记录}。最后一行写到一半（断电、被停）的跳过，下次重认。
    同一页认过两份（两台机器撞上）取后一份，但写到上限的不盖掉写完的。"""
    res = {}
    for f in sorted(Path(out).glob("v*.jsonl")):
        for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            old = res.get(r["page"])
            if not old or r.get("finish") != "length" or old.get("finish") == "length":
                res[r["page"]] = r
    return res


def pick(rows, vol=None, sample=0, pages=None):
    if pages:
        return [r for r in rows if int(r["page_1969"]) in pages]
    if vol:
        rows = [r for r in rows if int(r["vol"]) == vol]
    if sample:
        by = {}
        for r in rows:
            by.setdefault(r["ce"], []).append(r)
        rows = [rs[len(rs) * (2 * k + 1) // (2 * sample)] for rs in by.values() for k in range(min(sample, len(rs)))]
    return rows


def parse_pages(s):
    s = Path(s).read_text(encoding="utf-8") if s.endswith(".txt") else s
    return {int(x) for x in s.replace(",", " ").split()}


def in_hours(hours, now=None):
    a, b = hours
    return a <= (now or time.localtime()).tm_hour < b


def append(path, rec):
    """上次断在半行的先补个换行，免得把这一行也连坏。"""
    half = path.exists() and path.stat().st_size and not path.read_bytes().endswith(b"\n")
    with open(path, "ab") as f:
        f.write((b"\n" if half else b"") + (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))


def run(model, out, rows, prompt, workers=1, hours=(0, 24), ask=None, waiting=lambda: False, tag=""):
    """返回 (认了几页, 停下的原因)。原因空着是全认完了。"""
    ask = ask or (lambda png: val_lms.ask(model, prompt, png, MAX_TOKENS))
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if tag:
        rows = rows[::-1]
    done = load_results(out)
    todo = [r for r in rows if int(r["page_1969"]) not in done]
    print(f"要认 {len(rows)} 页，已有 {len(rows) - len(todo)} 页，还剩 {len(todo)} 页", flush=True)
    lock, st = threading.Lock(), {"n": 0, "err": 0, "why": "", "other": 0}
    t0 = time.time()

    def one(r):
        with lock:
            if not st["why"] and not in_hours(hours):
                st["why"] = "到钟点了"
            if not st["why"] and waiting():
                st["why"] = "让显卡"
            if st["why"]:
                return
            if int(r["page_1969"]) in load_results(out):  # 另一台刚认过
                st["other"] += 1
                return
        page, t = int(r["page_1969"]), time.time()
        try:
            txt, fin, reasoning, usage = ask((ROOT / "01_data_prep" / r["file"]).read_bytes())
            if reasoning:
                raise RuntimeError(f"模型还在思考（{reasoning} 字），关思考没生效")
        except Exception as e:  # 一页出错不停整批，不写结果，下次补；连着错 5 次就停
            with lock:
                st["err"] += 1
                print(f"第 {page} 页出错：{e} {getattr(e, 'read', lambda: b'')()[:300]}", flush=True)
                if st["err"] >= 5:
                    st["why"] = "连着 5 页出错"
            return
        rec = {"page": page, "vol": int(r["vol"]), "ce": r["ce"], "image": r["file"], "text": txt, "finish": fin,
               "tokens": usage.get("total_output_tokens"), "seconds": round(time.time() - t, 1), "model": model}
        with lock:
            st["err"], st["n"] = 0, st["n"] + 1
            append(out / f"v{rec['vol']:02d}{tag}.jsonl", rec)
            if st["n"] % 20 == 0 or fin != "stop" or st["n"] == len(todo):
                print(f"{time.strftime('%H:%M:%S')} [{st['n']}/{len(todo)}] 第 {page} 页 {fin} {len(txt)} 字，"
                      f"平均每页 {(time.time() - t0) / st['n']:.1f} 秒", flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    return st["n"], st["why"] or ("有页出错没认" if st["n"] + st["other"] < len(todo) else "")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("out")
    ap.add_argument("--vol", type=int)
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--pages")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--hours", default="8-22")
    ap.add_argument("--yield", dest="give", type=float)
    a = ap.parse_args()
    rows = pick(load_manifest(), a.vol, a.sample, parse_pages(a.pages) if a.pages else None)
    prompt = json.loads(val_lms.VAL.read_text(encoding="utf-8").splitlines()[0])["prompt"]
    kw = {"tag": "_her"} if val_lms.HER else {}
    if a.give is not None:
        import book_idle
        t0 = time.time()
        kw["waiting"] = lambda: time.time() - t0 >= a.give * 60 and book_idle.someone_waiting()
    n, why = run(a.model, a.out, rows, prompt, a.workers, tuple(int(x) for x in a.hours.split("-")), **kw)
    print(f"这次认了 {n} 页。{why or '全认完了'}", flush=True)
    sys.exit({"": 0, "到钟点了": 5, "让显卡": 6}.get(why, 1))


if __name__ == "__main__":
    main()
