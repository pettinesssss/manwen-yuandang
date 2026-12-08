"""广禄本识别：PDF 页渲染成图，送本机 LM Studio 或 Codex（GPT），只取拉丁转写层，原样存盘。

用法：
  uv run python scripts/guanglu_ocr.py render <册 1|2> <页> <输出目录>
  uv run python scripts/guanglu_ocr.py lms    <册 1|2> <页> <输出目录> [--model M]
  uv run python scripts/guanglu_ocr.py codex  <册 1|2> <页> <输出目录> [--workers N]
  uv run python scripts/guanglu_ocr.py deepseek <册 1|2> <页> <输出目录> [--workers N] [--skip 目录]（用量记在 usage.jsonl）
  uv run python scripts/guanglu_ocr.py agy    <册 1|2> <页> <输出目录> --model gemini-4-hydrogen-low [--workers N] [--skip 目录]
<页> 是 PDF 页号：`40`、`24-30,35`，或 `body`（该册全部正文页）。
每认完一页就写一个 <册>_<PDF页>.txt，已有的跳过，断了能接着跑。codex 模式另存 .log。
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
PDF = {1: ROOT / "00_raw_sources/广禄_第一册_荒字档.pdf", 2: ROOT / "00_raw_sources/广禄_第二册_昃字档.pdf"}
BODY = {1: (24, 141), 2: (13, 267)}  # 正文 PDF 页范围；书页 = PDF 页 - OFFSET
OFFSET = {1: 23, 2: 12}
DPI = 200
CODEX_MODEL = "gpt-6.2-sol"
CODEX = shutil.which("codex.cmd") or shutil.which("codex") or "codex"
PROMPT = (
    "This is a page of a printed book (1970). The text area has pairs of lines: a line of Latin-script "
    "Manchu transliteration, and under it a line of Chinese word glosses. At the bottom of the page there "
    "may be a Chinese translation paragraph.\n"
    "Transcribe ONLY the Latin transliteration lines, exactly as printed, one printed line per output line, "
    "top to bottom.\n"
    "- Keep every diacritic exactly (for example ū, š, ž, and any mark above or below a letter).\n"
    "- Keep asterisks *, parentheses ( ), brackets 【 】, ellipsis …… (also inside parentheses), commas and "
    "periods where printed.\n"
    "- Keep the circle ○ that marks the start of an entry.\n"
    "- Keep the small inline note markers exactly as printed, e.g. (註一), (註二), at their position in the line.\n"
    "- Keep folio numbers such as 54a/54b, 20b/21a, R85/R83, 2/R100b or 77 exactly where they appear.\n"
    "- Do not correct spelling, do not normalize, do not translate, do not add anything.\n"
    "- Apart from the note markers, ignore all Chinese text: gloss lines, date headings such as (萬曆三十五年三月), "
    "the translation paragraph, the running header and the page number.\n"
    "Output plain text only, no commentary, no markdown."
)


def parse_pages(s, vol):
    if s == "body":
        a, b = BODY[vol]
        return list(range(a, b + 1))
    out = []
    for part in s.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b) + 1)) if b else [int(a)]
    return out


def render(vol, pno):
    pix = pymupdf.open(PDF[vol])[pno - 1].get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY)
    return pix.tobytes("png")


def lms_page(model, png):
    body = {
        "model": model,
        "temperature": 0,
        "max_tokens": 3000,  # 正常一页不到 1300；本机模型偶尔陷进重复，限低了卡住的页很快截断
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
        ]}],
    }
    req = urllib.request.Request("http://127.0.0.1:1234/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        ch = json.load(r)["choices"][0]
    if ch.get("finish_reason") == "length":
        return ""  # 写满上限就是陷进重复了，当没认出
    txt = ch["message"]["content"] or ""
    return txt.split("</think>", 1)[1] if "</think>" in txt else txt


def codex_page(png, tmp_png, ans, log, prompt=None):
    tmp_png.write_bytes(png)
    if prompt is None:
        prompt = "The attached image is the page. Do not read, run or modify anything; answer from the image only.\n" + PROMPT
    with open(log, "w", encoding="utf-8") as lf:
        subprocess.run([CODEX, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "-m", CODEX_MODEL,
                        "-c", "model_reasoning_effort=medium", "-i", str(tmp_png), "-o", str(ans), "-"],
                       input=prompt.encode("utf-8"), stdout=lf, stderr=subprocess.STDOUT, timeout=1800)
    tmp_png.unlink(missing_ok=True)
    return ans.read_text(encoding="utf-8") if ans.exists() else ""


def deepseek_page(png, model="deepseek-flash", effort="low", max_tokens=8000):
    """DeepSeek 开放接口看图（密钥在用户环境变量 DEEPSEEK_API_KEY，按量付费）。返回 (文字, 用量)。"""
    key = os.environ.get("DEEPSEEK_API_KEY") or subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", "[Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY','User')"],
        capture_output=True, text=True).stdout.strip()
    body = {"model": model, "temperature": 0, "max_tokens": max_tokens, "reasoning_effort": effort,  # 低档也要想两三千字
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}}]}]}
    req = urllib.request.Request("https://api.deepseek.com/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=600) as r:
        d = json.load(r)
    ch = d["choices"][0]
    return ("" if ch.get("finish_reason") == "length" else ch["message"]["content"] or ""), d.get("usage", {})


AGY = shutil.which("agy") or str(Path.home() / "AppData/Local/agy/bin/agy.exe")


def agy_page(png, tmp_png, model, log, prompt=None):
    """agy（Gemini）只读看图：图先存进工程目录，让它打开这张图。prompt 不给就用识别提示。"""
    tmp_png.write_bytes(png)
    prompt = (f"Look at the image file {tmp_png.resolve().as_posix()} (open and view it). "
              "Do not read or modify any other file.\n" + (PROMPT if prompt is None else prompt))
    r = subprocess.run([AGY, "-p", prompt, "--model", model, "--mode", "plan", "--print-timeout", "600s"],
                       capture_output=True, timeout=900, stdin=subprocess.DEVNULL)
    out = r.stdout.decode("utf-8", "replace")
    log.write_text(out + "\n--- stderr ---\n" + r.stderr.decode("utf-8", "replace"), encoding="utf-8")
    tmp_png.unlink(missing_ok=True)
    return "" if r.returncode or "RESOURCE_EXHAUSTED" in out else out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["render", "lms", "codex", "agy", "deepseek"])
    ap.add_argument("vol", type=int)
    ap.add_argument("pages")
    ap.add_argument("out")
    ap.add_argument("--model", default="qwen/qwen3.8-27b")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--skip", help="这个目录里已有结果的页跳过（比如本机已认过的）")
    ap.add_argument("--max-tokens", type=int, default=8000, help="deepseek 用：单页输出上限（含思考）")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    def one(pno):
        stem = f"{a.vol}_{pno:03d}"
        if a.mode == "render":
            (out / f"{stem}.png").write_bytes(render(a.vol, pno))
            return
        dst = out / f"{stem}.txt"
        if dst.exists() and dst.stat().st_size:
            return
        if a.skip and (Path(a.skip) / f"{stem}.txt").exists():
            return
        t0 = time.time()
        png = render(a.vol, pno)
        if a.mode == "deepseek":
            try:
                txt, use = deepseek_page(png, max_tokens=a.max_tokens)
            except OSError as e:
                print(f"{stem}: 出错 {e}", flush=True)
                return
            with open(out / "usage.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"page": stem, **use}) + "\n")
        elif a.mode == "agy":
            txt = agy_page(png, out / f"_{stem}.png", a.model, out / f"{stem}.log")
        elif a.mode == "lms":
            try:
                txt = lms_page(a.model, png)
            except OSError as e:  # 超时等：记下跳过，不让整本停住
                print(f"{stem}: 出错 {e}", flush=True)
                return
        else:
            txt = codex_page(png, out / f"_{stem}.png", out / f"_{stem}.ans", out / f"{stem}.log")
            (out / f"_{stem}.ans").unlink(missing_ok=True)
        if not txt.strip():
            print(f"{stem}: 没拿到结果", flush=True)
            return
        dst.write_text(txt.strip() + "\n", encoding="utf-8")
        print(f"{stem}: {time.time() - t0:.0f}s", flush=True)

    pages = parse_pages(a.pages, a.vol)
    if a.workers > 1:
        with ThreadPoolExecutor(a.workers) as ex:
            list(ex.map(one, pages))
    else:
        for p in pages:
            one(p)


if __name__ == "__main__":
    sys.exit(main())
