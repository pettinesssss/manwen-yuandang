"""本机 LM Studio 里的压缩版模型不训练，直接认验证集。

用法：uv run python scripts/val_lms.py <模型名> <输出目录>
要先在 LM Studio 里加载模型、开着服务（1234 端口）；套一层 her_gpu.py 就走另一台电脑的显卡（模型以她那边装的为准）。每面写一个 <id>.txt，已有的跳过，断了能接着跑；
每面的用时、停下的原因、字数记在 meta.jsonl。指令用 val.jsonl 里的固定指令，不关思考就把思考部分去掉。
"""
import base64
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VAL = ROOT / "01_data_prep/datasets/val.jsonl"
MAX_TOKENS = 1200  # 验证集最长一面约 410 词元，给三倍；27B 不训练时会一直写 [UNCLEAR]，到上限就停（Claude 定）


HER = bool(os.environ.get("HER_GPU_URL"))  # 由 ~/.gpu/her_gpu.py 起的，走另一台电脑的显卡


def ask_her(prompt, png, max_tokens, ask=None):
    if ask is None:
        sys.path.insert(0, str(Path.home() / ".gpu"))
        from her_gpu import ask
    txt, fin, tim = ask(prompt, png, max_tokens)  # 重复惩罚用它默认的 1.1，1.0 会陷进重复
    return txt, fin, txt.find("</think>") + 1, {
        **tim, "total_output_tokens": tim.get("predicted_n")}


def ask(model, prompt, png, max_tokens=MAX_TOKENS):
    if HER:
        return ask_her(prompt, png, max_tokens)
    # 走 LM Studio 自己的接口：OpenAI 兼容接口关不掉思考（2026-11-30 试过，第一面光思考就写满上限）
    body = {
        "model": model, "temperature": 0, "max_output_tokens": max_tokens, "reasoning": "off", "store": False,
        "input": [
            {"type": "image", "data_url": "data:image/png;base64," + base64.b64encode(png).decode()},
            {"type": "text", "content": prompt},
        ],
    }
    req = urllib.request.Request("http://127.0.0.1:1234/api/v1/chat", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        resp = json.load(r)
    txt = "".join(o.get("content") or "" for o in resp.get("output", []) if o.get("type") == "message")
    reasoning = sum(len(o.get("content") or "") for o in resp.get("output", []) if o.get("type") == "reasoning")
    if "</think>" in txt:
        reasoning += len(txt.split("</think>", 1)[0])
        txt = txt.split("</think>", 1)[1]
    st = resp.get("stats", {})
    fin = "length" if st.get("total_output_tokens", 0) >= max_tokens else "stop"
    return txt.strip(), fin, reasoning, st


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    model, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    val = [json.loads(l) for l in VAL.read_text(encoding="utf-8").splitlines() if l.strip()]
    errors = 0
    for i, rec in enumerate(val, 1):
        dst = out / f"{rec['id']}.txt"
        if dst.exists():
            continue
        t = time.time()
        try:
            txt, fin, reasoning, usage = ask(model, rec["prompt"], (ROOT / rec["image"]).read_bytes())
        except Exception as e:  # 一面出错不停整批，记下来，结果文件不写，下次重跑会补；连错 3 面就停
            print(f"[{i}/{len(val)}] {rec['id']} 出错：{e} {getattr(e, 'read', lambda: b'')()[:300]}", flush=True)
            errors += 1
            if errors >= 3:
                sys.exit("连着 3 面出错，整批停下")
            continue
        errors = 0
        dst.write_text(txt, encoding="utf-8")
        m = {"id": rec["id"], "seconds": round(time.time() - t, 1), "finish": fin, "reasoning_chars": reasoning,
             "out_chars": len(txt), "usage": usage}
        with open(out / "meta.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
        print(f"[{i}/{len(val)}] {rec['id']} {m['seconds']}s {fin} 出 {len(txt)} 字", flush=True)
        if reasoning:
            dst.unlink()
            sys.exit(f"{model} 还在思考（{reasoning} 字），关思考没生效，整批停下")


if __name__ == "__main__":
    main()
