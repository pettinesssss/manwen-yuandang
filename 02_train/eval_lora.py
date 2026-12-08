"""路线 A：拿 Qwen3.5-9B（可带训出来的 LoRA）认验证集，每面写一个 <id>.txt，已有的跳过。

用法（经显卡排队，见 run_a.sh）：
  python 02_train/eval_lora.py --out 03_ocr_outputs/val_bench/a_lora60 --adapter 02_train/runs/a_smoke/ckpt-60
不给 --adapter 就是不训练的原版 9B。用时、出了多少词元、显存峰值写进 <out>/meta.jsonl。
贪心解码（不抽样），指令和训练时一模一样。
"""
import argparse
import json
import sys
import time
from pathlib import Path

import torch
from transformers import StoppingCriteriaList

sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_lora import DS, ROOT, build, load_jsonl, load_model, ram_gb, run_and_exit  # noqa: E402


class RepeatStop:
    """重复就停：新出的词元末尾，同一小段（1–80 个词元）连着出现 4 遍就停（Claude 定；
    原来只查到 30，27B 三句一循环约 40 个词元没抓到）。
    这里出字每秒才两个，陷进重复写满上限一面要 10 分钟；停下时已写的字照留，不删。"""

    def __init__(self, start):
        self.start = start

    def __call__(self, input_ids, scores, **kw):
        t = input_ids[0, self.start:].tolist()
        for p in range(1, 81):
            if len(t) >= 4 * p and t[-p:] == t[-2 * p:-p] == t[-3 * p:-2 * p] == t[-4 * p:-3 * p]:
                return torch.ones(1, dtype=torch.bool, device=input_ids.device)
        return torch.zeros(1, dtype=torch.bool, device=input_ids.device)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--adapter")
    ap.add_argument("--max-new", type=int, default=1200)  # 验证集最长一面约 1400 字
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", help="只认这几面，逗号分开，如 p0073,p0200")
    ap.add_argument("--data", help="换一份要认的页（jsonl，每行 id、image、prompt），默认验证集")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    t = time.time()
    processor, model = load_model()
    if a.adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, ROOT / a.adapter)
    model.eval()
    print(f"模型读好了，{time.time() - t:.0f} 秒", flush=True)
    val = load_jsonl(ROOT / a.data if a.data else DS / "val.jsonl")
    if a.ids:
        val = [r for r in val if r["id"] in a.ids.split(",")]
    if a.limit:
        val = val[:a.limit]
    eos = [processor.tokenizer.convert_tokens_to_ids("<|im_end|>"), processor.tokenizer.eos_token_id]
    torch.cuda.reset_peak_memory_stats()
    for i, rec in enumerate(val, 1):
        dst = out / f"{rec['id']}.txt"
        if dst.exists():
            continue
        t = time.time()
        enc = {k: v.to("cuda") for k, v in build(processor, rec, False).items()}
        with torch.no_grad():
            gen = model.generate(**enc, max_new_tokens=a.max_new, do_sample=False, eos_token_id=eos,
                                 stopping_criteria=StoppingCriteriaList([RepeatStop(enc["input_ids"].shape[1])]))
        new = gen[0, enc["input_ids"].shape[1]:]
        txt = processor.tokenizer.decode(new, skip_special_tokens=True).strip()
        dst.write_text(txt, encoding="utf-8")
        m = {"id": rec["id"], "seconds": round(time.time() - t, 1), "new_tokens": int(new.shape[0]),
             "hit_limit": int(new.shape[0]) >= a.max_new, "prompt_tokens": int(enc["input_ids"].shape[1]),
             "vram_peak_gb": round(torch.cuda.max_memory_reserved() / 2**30, 2), "ram_gb": ram_gb()}
        with open(out / "meta.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(m) + "\n")
        print(f"[{i}/{len(val)}] {m}", flush=True)


if __name__ == "__main__":
    run_and_exit(main)
