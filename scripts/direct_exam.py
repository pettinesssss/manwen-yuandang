"""网上几家大模型不训练、只给图，直接认老满文的考试（制作人 2026-12-02 要的，做法是 Claude 定的）。

用法：
  uv run python scripts/direct_exam.py run <考生> [--workers N]     认考题 10 面，已有的跳过
  uv run python scripts/direct_exam.py score                        各家和我们的模型在同样 10 面上并排打分
考生见 WHO。考题是验证集每 7 面抽 1 面，共 10 面。图单独放进空的临时文件夹，文件名不带页码，看不到项目里的答案。
结果在 03_ocr_outputs/direct_exam/<考生>/<id>.txt，原样回答和日志在同目录 .log，用时在 meta.jsonl。
"""
import argparse
import base64
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import val_score as V  # noqa: E402
from tr_exam_run import AGY, CODEX, ds_key  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "03_ocr_outputs/direct_exam"
OURS = ROOT / "03_ocr_outputs/val_bench/r3_s2b_400_q8"
WHO = {  # 用高档思考，量的是各家能到多好
    "hydrogen": ("agy", "gemini-4-hydrogen-high"),
    "neon": ("agy", "gemini-4-neon-high"),
    "carbon": ("agy", "gemini-4-carbon-high"),
    "sol": ("codex", "gpt-6.2-sol"),
    "astra": ("codex", "gpt-6.2-astra"),
    "deepseek": ("deepseek", "deepseek-flash high"),
    "deepseek-low": ("deepseek", "deepseek-flash low"),  # 高档 10 面里 9 面想到三万二千词元的上限也没写答案，补考低档
}
PROMPT = """This image is one page of the Manwen Yuandang, a handwritten Manchu archive of the early 17th century, written in Old Manchu script WITHOUT dots and circles. Text runs vertically top to bottom; columns go from left to right.

Transcribe the whole page into Möllendorff romanization.
- Read what is written on this page. Where the dotless script is ambiguous (k/g/h, t/d, o/u, a/e), choose the reading that makes the correct Manchu word.
- Keep old spellings as written; do not modernize (for example write -bi where the page has -bi, even if later Manchu has -fi).
- Put ○ where the page has a circle that opens an entry. Use . and , for the punctuation dots.
- Text that is crossed or inked out but still readable: [DEL: text]. Crossed out and unreadable: [DEL].
- Words added between the columns: [INSERT: text] at the place where they belong.
- Anything you cannot read: [UNCLEAR]. Do not invent text and do not fill in from memory of any published edition.
- Write one continuous line of text, with no line breaks for columns, no Chinese, no translation.

Put only the transcription between <T> and </T>."""
REPLY_RE = re.compile(r"<T>(.*?)(?:</T>|$)", re.S)


def items():
    return V.load_val()[3::7]


def extract(reply):
    """取最后一对 <T> 里的字；没有就算没交卷。"""
    m = REPLY_RE.findall(reply)
    return " ".join(m[-1].split()) if m else ""


def ask_deepseek(model, png, work):
    model, effort = model.split()
    body = {"model": model, "max_tokens": 32000, "thinking": {"type": "enabled"}, "reasoning_effort": effort,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
                {"type": "text", "text": PROMPT}]}]}
    req = urllib.request.Request("https://api.deepseek.com/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + ds_key()})
    with urllib.request.urlopen(req, timeout=1800) as r:
        d = json.load(r)
    ch = d["choices"][0]
    return ch["message"].get("content") or "", f"{ch.get('finish_reason')} {json.dumps(d.get('usage', {}))}"


def ask_codex(model, png, work):
    (work / "page.png").write_bytes(png)
    ans = work / "answer.txt"
    r = subprocess.run([CODEX, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "-m", model,
                        "-c", "model_reasoning_effort=high", "-i", str(work / "page.png"), "-o", str(ans), "-"],
                       input=("The attached image is the page. Do not run commands or read any file; answer from the image only.\n"
                              + PROMPT).encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1800, cwd=work)
    return (ans.read_text(encoding="utf-8") if ans.exists() else ""), r.stdout.decode("utf-8", "replace")


def ask_agy(model, png, work):
    (work / "page.png").write_bytes(png)
    p = (f"Open and view the image file {(work / 'page.png').as_posix()}. Do not read any other file, do not run commands, "
         "do not search the web, do not modify anything.\n" + PROMPT)
    r = subprocess.run([AGY, "-p", p, "--model", model, "--mode", "plan", "--print-timeout", "1500s"],
                       capture_output=True, timeout=1800, stdin=subprocess.DEVNULL, cwd=work)
    out = r.stdout.decode("utf-8", "replace")
    return out, out + "\n--- stderr ---\n" + r.stderr.decode("utf-8", "replace")


def run(who, workers):
    kind, model = WHO[who]
    ask = {"deepseek": ask_deepseek, "codex": ask_codex, "agy": ask_agy}[kind]
    d = OUT / who
    d.mkdir(parents=True, exist_ok=True)

    def one(rec):
        dst = d / f"{rec['id']}.txt"
        if dst.exists():
            return
        t = time.time()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            try:
                reply, log = ask(model, (ROOT / rec["image"]).read_bytes(), Path(td))
            except Exception as e:  # 断网、超时：不写结果，重跑补
                print(f"{who} {rec['id']} 出错：{e} {getattr(e, 'read', lambda: b'')()[:300]}", flush=True)
                return
        (d / f"{rec['id']}.log").write_text(reply + "\n=====\n" + log, encoding="utf-8")
        txt, sec = extract(reply), round(time.time() - t, 1)
        if not txt:
            print(f"{who} {rec['id']} 没交卷（{sec} 秒），看 .log", flush=True)
            return
        dst.write_text(txt, encoding="utf-8")
        with open(d / "meta.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": rec["id"], "seconds": sec, "chars": len(txt)}) + "\n")
        print(f"{who} {rec['id']} {sec} 秒 {len(txt)} 字", flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, items()))


def score():
    recs = items()
    val = V.load_val()
    # 等长瞎编：拿另一面的答案截成一样长（和 02_train/路线对比.md 同一个意思），错字率明显低于它才算真在看图
    other = {r["id"]: val[(i + 35) % len(val)]["label"] for i, r in enumerate(val)}
    table = []
    for name, d in [("ours", OURS)] + [(w, OUT / w) for w in WHO]:
        tot, per, miss, unc = Counter(), [], 0, 0
        for r in recs:
            p = d / f"{r['id']}.txt"
            if not p.exists():
                miss += 1
                per.append(None)
                continue
            h = p.read_text(encoding="utf-8")
            s = V.score_page(r["label"], h)
            for k in ("chars", "dist", "text_chars", "text_dist"):
                tot[k] += s[k]
            tot["fake"] += V.score_page(r["label"], other[r["id"]][:len(h)])["dist"]
            unc += h.count("[UNCLEAR]")
            per.append(s["dist"] / s["chars"])
        if tot["chars"]:
            table.append((name, tot["dist"] / tot["chars"], tot["text_dist"] / tot["text_chars"], tot["fake"] / tot["chars"], unc, miss, per))
    print("考生          错字率  去占位符  等长瞎编  看不清  没交  逐面")
    for n, a, b, c, unc, miss, per in table:
        print(f"{n:12} {a:6.1%} {b:7.1%} {c:8.1%} {unc:6} {miss:5}  " + " ".join("—" if x is None else f"{x:.0%}" for x in per))
    print("考题：" + " ".join(r["id"] for r in recs))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["run", "score"])
    ap.add_argument("who", nargs="?", choices=list(WHO))
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    run(a.who, a.workers) if a.mode == "run" else score()
