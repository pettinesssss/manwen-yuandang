"""其余 38 册按册的次序一册接一册翻（translation_flow.md 5.9，做法 Claude 定）。

用法：python scripts/tr_books.py [--floor 26] [--workers 3] [--from 張字]
  每册开翻前查一次 Gemini 每周额度（agy /usage），剩的不到 --floor 就停，等重置后重跑同一条接着做。
  每册调 tr_run.py --book <册名>，它只翻缺的页；撞到 429 它自己停，这里也跟着停。
  进度一行一行追加到 05_translation/run/books.log。
  --fix：改成一册接一册调 tr_run.py --fix（40 册，含荒字、昃字），把检查不过的页退回改；进度记在 run/fix.log（2026-12-07 加，换新专名表以后用）。
"""
import argparse
import csv
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "05_translation" / "run" / "books.log"
NAME = {"huang": "荒字", "ze": "昃字"}


def weekly_left():
    """Gemini 每周额度还剩百分之几；查不到返回 None。"""
    try:
        out = subprocess.run(["agy", "-p", "/usage", "--print-timeout", "60s"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=120).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"Gemini Models\s+Weekly Limit Remaining\s+(\d+)%", out)
    return int(m.group(1)) if m else None


def log(msg):
    line = f"{time.strftime('%m-%d %H:%M')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--floor", type=int, default=26)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--from", dest="start", default="")
    ap.add_argument("--fix", action="store_true")
    a = ap.parse_args()
    global LOG
    books = [r["ce"] for r in csv.DictReader((ROOT / "01_data_prep" / "ce_list.csv").open(encoding="utf-8"))
             if r["ce"] not in ("荒字", "昃字")]
    if a.fix:
        LOG = LOG.parent / "fix.log"
        books = ["huang", "ze"] + books
    verb = "改" if a.fix else "翻"
    if a.start:
        books = books[books.index(a.start):]
    for b in books:
        left = weekly_left()
        if left is None:
            log(f"查不到 Gemini 额度，停在《{b}》前")
            return 2
        if left < a.floor:
            log(f"Gemini 每周额度剩 {left}%，不到 {a.floor}%，停在《{NAME.get(b, b)}》前（接着做用 --from {b}）")
            return 0
        log(f"开{verb}《{NAME.get(b, b)}》，Gemini 每周额度剩 {left}%")
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "tr_run.py"), "--book", b, "--workers", str(a.workers)]
                           + (["--fix"] if a.fix else []),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        (LOG.parent / b).mkdir(exist_ok=True)
        (LOG.parent / b / ("fix_stdout.txt" if a.fix else "books_stdout.txt")).write_text(r.stdout + r.stderr, encoding="utf-8")
        tail = [x for x in r.stdout.splitlines() if x.startswith("* 做完")]
        log(f"《{NAME.get(b, b)}》{tail[-1][2:] if tail else '没出汇总'}，退出码 {r.returncode}")
        if "额度用完了（429）" in r.stdout or r.returncode:  # 只认 tr_run 停工那句，页号、词数里也会有 429
            log("Gemini 额度用完了（429）或出错，停下" + ("" if not r.returncode else "：" + r.stderr.strip()[-300:]))
            return 1
    log(f"全部 {len(books)} 册{verb}完")
    return 0


if __name__ == "__main__":
    sys.exit(main())
