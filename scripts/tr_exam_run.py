"""满译汉考试派活（translation_flow.md 第 8 节）。

用法：python scripts/tr_exam_run.py --who ds-off,ds-low,hydrogen,neon,sol,astra [--nocard] [--pages v1_p040,...]
  每家每页交一次，交回的 JSON 存 05_translation/exam/out/<家>[-nocard]/<页>.json，原样回答存 .raw.txt；
  记一行到 exam/runlog.csv：用时、token、DeepSeek 估的钱、GPT 每周额度。已有结果的页跳过（断了重跑同一条）。
  Gemini 的额度要在跑前跑后各查一次 agy /usage（只能在 PowerShell 里查）。
  DeepSeek 只在空闲时段发（工作日 9–12、14–18 点是高峰，见 translation_flow.md 第 9 节），高峰时不发，加 --force 才发。
"""
import argparse
import csv
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import xmh_ocr_run as xr  # noqa: E402  共用 weekly_used

ROOT = Path(__file__).resolve().parent.parent
EXAM = ROOT / "05_translation" / "exam"
RUNLOG = EXAM / "runlog.csv"
CODEX = shutil.which("codex.cmd") or shutil.which("codex")
AGY = shutil.which("agy") or str(Path.home() / "AppData/Local/agy/bin/agy.exe")
# 参加考试的几种配法（Claude 定档位；Gemini 两种是制作人 2026-11-30 点的）
WHO = {
    "ds-off": ("deepseek", {"thinking": {"type": "disabled"}, "max_tokens": 16000}),
    "ds-low": ("deepseek", {"thinking": {"type": "enabled"}, "reasoning_effort": "low", "max_tokens": 32000}),
    "hydrogen": ("agy", "gemini-4-hydrogen-medium"),
    "neon": ("agy", "gemini-4-neon-medium"),
    "sol": ("codex", "gpt-6.2-sol"),
    "astra": ("codex", "gpt-6.2-astra"),
}
WORKERS = {"deepseek": 4, "agy": 2, "codex": 3}
PRICE_IN, PRICE_OUT = 1.0, 4.0  # 元 / 百万 token，空闲时段（2026-11-30 查）
CARD_RULE = ("* 最后附了查词卡：每个词可能的切法、词典义项（带编号）、词组、词尾说明、相似例句。逐词那层每个词从卡里选一种切法和"
             "一个义项编号；卡里都不合适就写\"词典外\"，并在这一条加 \"why\" 写理由。卡里的例句只是参考，不一定和这一页同义。")
SENSE_RULE = ("* sense 写查词卡里的义项编号（如 `hendumbi#1`）；单独成词的格助词（be、de、i、ci 等）可以写卡里\"词尾\"那节的编号；"
              "都不合适写 \"词典外\" 并加 \"why\"。")
NOCARD_RULE = "* 这次没有查词卡，凭你自己的满文知识译。"
NOCARD_SENSE = "* 这次没有查词卡，sense 一律写空字符串 \"\"；split 照你的理解切。"
lock = threading.Lock()


def peak_now():
    t = datetime.datetime.now()
    return t.weekday() < 5 and (9 <= t.hour < 12 or 14 <= t.hour < 18)


def build_prompt(key, nocard):
    tpl = (ROOT / "05_translation" / "prompt_tr.md").read_text(encoding="utf-8")
    card = "" if nocard else "\n## 查词卡\n\n" + (EXAM / "cards" / f"{key}.md").read_text(encoding="utf-8")
    for k, v in {"{CARD_RULE}": NOCARD_RULE if nocard else CARD_RULE, "{SENSE_RULE}": NOCARD_SENSE if nocard else SENSE_RULE,
                 "{REDLINE}": "",  # 红线词那条 2026-12-01 才加进正式翻译，考试照考时的交代不带
                 "{PAGE}": key, "{TEXT}": (EXAM / "input" / f"{key}.txt").read_text(encoding="utf-8").strip(),
                 "{CTX}": (EXAM / "input" / f"{key}.ctx.txt").read_text(encoding="utf-8").strip(), "{CARD}": card}.items():
        tpl = tpl.replace(k, v)
    return tpl


def extract_json(text):
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        return None
    try:
        return json.loads(text[a:b + 1])
    except json.JSONDecodeError:
        return None


def ds_key():
    return os.environ.get("DEEPSEEK_API_KEY") or subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", "[Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY','User')"],
        capture_output=True, text=True).stdout.strip()


def call_deepseek(opts, prompt, work):
    body = {"model": "deepseek-flash", "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}], **opts}
    if opts.get("thinking", {}).get("type") == "disabled":
        body["temperature"] = 0
    req = urllib.request.Request("https://api.deepseek.com/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + ds_key()})
    with urllib.request.urlopen(req, timeout=1800) as r:
        d = json.load(r)
    ch, u = d["choices"][0], d.get("usage", {})
    text = ch["message"].get("content") or ""
    cost = (u.get("prompt_tokens", 0) * PRICE_IN + u.get("completion_tokens", 0) * PRICE_OUT) / 1e6
    note = "length" if ch.get("finish_reason") == "length" else ""
    return text, {"tok_in": u.get("prompt_tokens"), "tok_out": u.get("completion_tokens"), "yuan": round(cost, 4), "note": note}


def call_codex(model, prompt, work):
    out, log = work / "answer.txt", work / "codex.log"
    cmd = [CODEX, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "-m", model,
           "-c", "model_reasoning_effort=medium", "-o", str(out), "-"]
    with open(log, "wb") as lf:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=lf, stderr=subprocess.STDOUT, cwd=work)
        try:
            p.communicate(prompt.encode("utf-8"), timeout=1800)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            p.wait()
    t = log.read_text(encoding="utf-8", errors="replace")
    sid = re.search(r"session id:\s*(\S+)", t)
    tok = re.search(r"tokens used\s*\n\s*([\d,]+)", t)
    meta = {"tok_in": tok.group(1).replace(",", "") if tok else "", "weekly": xr.weekly_used(sid.group(1)) if sid else None,
            "note": "usage_limit" if "usage limit" in t else ""}
    return (out.read_text(encoding="utf-8") if out.exists() else ""), meta


def call_agy(model, prompt, work):
    pf = work / "prompt.md"
    pf.write_text(prompt, encoding="utf-8")
    ask = (f"读文件 {pf.as_posix()}，照里面的交代翻译。不要读别的文件，不要改任何文件，不要上网。"
           "最后只输出那个 JSON 对象，不要别的文字。")
    r = subprocess.run([AGY, "-p", ask, "--model", model, "--mode", "plan", "--print-timeout", "1500s"],
                       capture_output=True, timeout=1800, stdin=subprocess.DEVNULL, cwd=work)
    out = r.stdout.decode("utf-8", "replace")
    err = r.stderr.decode("utf-8", "replace")
    return out, {"note": "429" if "RESOURCE_EXHAUSTED" in out + err else ""}


def run_one(who, key, nocard, stop):
    if stop.is_set():
        return
    kind, cfg = WHO[who]
    name = who + ("-nocard" if nocard else "")
    od = EXAM / "out" / name
    od.mkdir(parents=True, exist_ok=True)
    if (od / f"{key}.json").exists():
        return
    prompt = build_prompt(key, nocard)
    status, meta, tries = "fail", {}, 0
    for tries in (1, 2):  # 交回的不是 JSON 就再要一次，记下要了几次
        t0 = time.time()
        with tempfile.TemporaryDirectory() as td:
            try:
                text, meta = {"deepseek": call_deepseek, "codex": call_codex, "agy": call_agy}[kind](cfg, prompt, Path(td))
            except Exception as e:  # 网络、超时：记下来，下一次重跑补
                text, meta = "", {"note": f"{type(e).__name__}: {e}"[:200]}
        secs = int(time.time() - t0)
        (od / f"{key}.raw{tries}.txt").write_text(text, encoding="utf-8")
        js = extract_json(text)
        if meta.get("note") in ("usage_limit", "429"):
            stop.set()
            status = meta["note"]
            break
        if js is not None:
            status = "ok"
            (od / f"{key}.json").write_text(json.dumps(js, ensure_ascii=False, indent=1), encoding="utf-8")
            break
    with lock:
        new = not RUNLOG.exists()
        with open(RUNLOG, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["who", "page", "status", "tries", "secs", "tok_in", "tok_out", "yuan", "weekly", "note", "time"])
            w.writerow([name, key, status, tries, secs, meta.get("tok_in", ""), meta.get("tok_out", ""), meta.get("yuan", ""),
                        meta.get("weekly", ""), meta.get("note", ""), time.strftime("%Y-%m-%d %H:%M:%S")])
        print(f"{name} {key} {status} tries={tries} {secs}s {meta}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--who", required=True)
    ap.add_argument("--nocard", action="store_true")
    ap.add_argument("--pages", default="")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    keys = a.pages.split(",") if a.pages else [k for g in json.loads((EXAM / "exam.json").read_text(encoding="utf-8"))
                                                for k in g["keys"]]
    whos = a.who.split(",")
    if any(WHO[w][0] == "deepseek" for w in whos) and peak_now() and not a.force:
        sys.exit("现在是 DeepSeek 高峰时段（价钱翻倍），不发；空闲时段再跑，或加 --force")
    stops = {k: threading.Event() for k in WORKERS}
    pools = {k: ThreadPoolExecutor(n) for k, n in WORKERS.items()}
    futs = [pools[WHO[w][0]].submit(run_one, w, k, a.nocard, stops[WHO[w][0]]) for w in whos for k in keys]
    for f in futs:
        f.result()


if __name__ == "__main__":
    main()
