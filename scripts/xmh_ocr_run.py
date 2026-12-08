"""《新满汉大词典》批量转文字：切图 → 交给 GPT（codex exec）→ 存每页结果。

断了重跑同一条命令就接着做（已有非空结果的页跳过）。
GPT 每周额度用到 --stop-at 以上、或撞到额度上限，就不再开新页。
用法：
  python scripts/xmh_ocr_run.py --pages 126-155 [--workers 3] [--stop-at 90]
记录：05_translation/xmh/ocr/runlog.csv（每页用时、token、跑完时的每周额度）
"""
import argparse
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402

from xmh_crop import crop_page, page_array, split_rows  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PDF = ROOT / "00_raw_sources" / "新满汉大词典_胡增益.pdf"
XMH = ROOT / "05_translation" / "xmh"
OUT = XMH / "ocr"
IMG = OUT / "img"
LOGS = OUT / "logs"
PROMPT = XMH / "prompt_ocr.md"
RUNLOG = OUT / "runlog.csv"
CODEX = shutil.which("codex")
SESSIONS = Path.home() / ".codex" / "sessions"

lock = threading.Lock()
stop = threading.Event()


def parse_pages(spec):
    pages = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        pages += list(range(int(a), int(b or a) + 1))
    return pages


def make_crops(doc, n):
    names = [IMG / f"p{n:04d}_{s}.png" for s in ("L1", "L2", "R1", "R2")]
    if all(p.exists() for p in names):
        return names
    a = page_array(doc, n)
    ink, top, bottom, gutter = crop_page(a)
    i = 0
    for x0, x1 in ((0, gutter), (gutter, a.shape[1])):
        cut = split_rows(ink[:, x0:x1], top, bottom)
        for y0, y1 in ((top, cut), (cut, bottom)):
            im = Image.fromarray(a[y0:y1, x0:x1])
            im.resize((im.width * 2, im.height * 2), Image.LANCZOS).save(names[i], optimize=True)
            i += 1
    return names


def weekly_used(session_id):
    files = glob.glob(str(SESSIONS / "*" / "*" / "*" / f"rollout-*{session_id}.jsonl"))
    if not files:
        return None
    last = None
    with open(files[0], encoding="utf-8") as f:
        for line in f:
            if '"rate_limits"' in line:
                last = line
    if not last:
        return None
    m = re.search(r'"used_percent":\s*([\d.]+)[^{}]*"window_minutes":\s*10080', last) or \
        re.search(r'"window_minutes":\s*10080[^{}]*"used_percent":\s*([\d.]+)', last)
    return float(m.group(1)) if m else None


def run_page(n, imgs, args):
    codex_page(f"p{n:04d}", imgs, PROMPT, OUT / f"p{n:04d}.md", LOGS / f"p{n:04d}.log", RUNLOG, args)


def codex_page(key, imgs, prompt, out, log, runlog, args):
    """交给 GPT 认一页（只读沙盒）；记一行用时、token、每周额度。广禄本那边也用它。"""
    cmd = [CODEX, "exec", "--sandbox", "read-only", "--skip-git-repo-check",
           "-m", args.model, "-c", f"model_reasoning_effort={args.effort}"]
    for p in imgs:
        cmd += ["-i", str(p)]
    cmd += ["-o", str(out), "-"]
    t0 = time.time()
    status = "ok"
    with open(log, "wb") as lf:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=lf, stderr=subprocess.STDOUT, cwd=out.parent)
        try:
            proc.communicate(Path(prompt).read_bytes(), timeout=args.timeout * 60)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
            proc.wait()
            status = "timeout"
    secs = int(time.time() - t0)
    text = log.read_text(encoding="utf-8", errors="replace")
    sid = re.search(r"session id:\s*(\S+)", text)
    tok = re.search(r"tokens used\s*\n\s*([\d,]+)", text)
    used = weekly_used(sid.group(1)) if sid else None
    if "usage limit" in text:
        status = "usage_limit"
        stop.set()
    if status == "ok" and (proc.returncode != 0 or not out.exists() or out.stat().st_size == 0):
        status = f"fail({proc.returncode})"
    if status != "ok" and out.exists() and out.stat().st_size == 0:
        out.unlink()
    if used is not None and used >= args.stop_at:
        stop.set()
    with lock:
        new = not runlog.exists()
        with open(runlog, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["page", "status", "secs", "tokens", "weekly_used", "model", "effort", "time"])
            w.writerow([key, status, secs, tok.group(1).replace(",", "") if tok else "", used,
                        args.model, args.effort, time.strftime("%Y-%m-%d %H:%M:%S")])
        print(f"{key} {status} {secs}s tokens={tok.group(1) if tok else '?'} weekly={used}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", required=True)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--model", default="gpt-6.2-sol")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--stop-at", type=float, default=90)
    ap.add_argument("--timeout", type=int, default=15, help="每页最多几分钟")
    args = ap.parse_args()
    for d in (OUT, IMG, LOGS):
        d.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(PDF)
    todo = [n for n in parse_pages(args.pages)
            if not ((OUT / f"p{n:04d}.md").exists() and (OUT / f"p{n:04d}.md").stat().st_size > 0)]
    print(f"{len(todo)} pages to do", flush=True)

    def job(n):
        if stop.is_set():
            return
        with lock:
            imgs = make_crops(doc, n)
        run_page(n, imgs, args)

    with ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(job, todo))
    if stop.is_set():
        print("STOPPED: weekly quota threshold or usage limit reached", flush=True)


if __name__ == "__main__":
    main()
