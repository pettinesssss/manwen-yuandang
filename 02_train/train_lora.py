"""路线 A：Qwen3.5-9B 普通 LoRA 训练（本机 R9700）。

用法（经显卡排队，见 run_a.sh）：
  python 02_train/train_lora.py --out 02_train/runs/a_smoke --steps 60 --save-every 20 [--stop-at 30]
每 --save-every 步存一次盘（LoRA 权重 + 优化器 + 学习率进度 + 随机数状态 + 数据顺序），
同一个 --out 再跑一次就从最新的存盘接着训。--stop-at 是测断点续训用的：训到这一步直接退出、不存盘，
模拟中途被停。每步的损失、用时、显存写进 <out>/train_log.jsonl。

做法（Claude 定）：bf16 普通 LoRA（不量化），r=16、alpha=32，挂在文字部分和看图部分的线性层上；
一次喂一面，攒 --accum 面更新一次；只在标签那段算损失；训练和识别都不开思考，指令用 val.jsonl 里那条固定指令。
"""
import argparse
import json
import math
import os
import random
import shutil
import sys
import time
from pathlib import Path

import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from span_mask import token_mask  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MODEL = Path(os.environ.get("MODEL_DIR", "~/models/Qwen3.5-9B"))  # Colab 上用 MODEL_DIR 指到 27B
DS = ROOT / "01_data_prep/datasets"
TARGET = (r".*\.language_model\..*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj|in_proj_qkv|in_proj_z|out_proj)"
          r"|.*\.visual\.blocks\.\d+\.(attn\.qkv|attn\.proj|mlp\.linear_fc1|mlp\.linear_fc2)")


def ram_gb():
    """本进程占的专用内存（Private Bytes），GB。Linux（Colab）上取常驻内存 VmRSS。"""
    if os.name != "nt":
        for line in open("/proc/self/status"):
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 2**20, 2)
        return 0.0
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                           "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                                           "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]
    c = PMC()
    c.cb = ctypes.sizeof(c)
    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    f = ctypes.WinDLL("psapi").GetProcessMemoryInfo
    f.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD)
    f(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return round(c.PrivateUsage / 2**30, 2)


def load_jsonl(p):
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


def jitter(img, rng):
    """训练时给真页做小变形，免得背图（Claude 定）：微转、拉长压扁、局部扭曲、明暗、糊一点、笔画粗细。标签不动。"""
    import cv2
    import numpy as np
    a = np.asarray(img.convert("L")).astype(np.float32)
    h, w = a.shape
    paper = float(np.percentile(a, 80))
    sx, sy = rng.uniform(0.92, 1.08), rng.uniform(0.92, 1.08)
    W, H = int(w * sx), int(h * sy)
    M = cv2.getRotationMatrix2D((w / 2, h / 2), rng.uniform(-1.5, 1.5), 1.0)
    M = np.diag([sx, sy]) @ M
    a = cv2.warpAffine(a, M, (W, H), flags=cv2.INTER_LINEAR, borderValue=paper)
    g = np.random.default_rng(rng.randint(0, 1 << 30))
    sig, amp = rng.uniform(8, 24), rng.uniform(0, 2.2)
    d = [cv2.GaussianBlur(g.normal(0, 1, (H, W)).astype(np.float32), (0, 0), sig) for _ in range(2)]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    a = cv2.remap(a, xx + d[0] / d[0].std() * amp, yy + d[1] / d[1].std() * amp, cv2.INTER_LINEAR, borderValue=paper)
    r = rng.random()
    if r < 0.2:
        a = cv2.erode(a, np.ones((2, 2), np.uint8))  # 墨是黑的，腐蚀等于加粗
    elif r < 0.35:
        a = a * 0.5 + cv2.dilate(a, np.ones((2, 2), np.uint8)) * 0.5
    if rng.random() < 0.4:
        a = cv2.GaussianBlur(a, (0, 0), rng.uniform(0.3, 0.9))
    a = (a - paper) * rng.uniform(0.75, 1.2) + paper + rng.uniform(-15, 10) + g.normal(0, rng.uniform(0, 5), a.shape)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).convert("RGB")


def build(processor, rec, with_label, rng=None):
    """返回送进模型的一组张量；with_label 时在指令后面接上标签，并给出只盖住标签的 labels。给了 rng 就先随机变形图。"""
    msgs = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": rec["prompt"]}]}]
    text = processor.apply_chat_template(msgs, add_generation_prompt=True, enable_thinking=False, tokenize=False)
    img = Image.open(ROOT / rec["image"]).convert("RGB")
    if rng:
        img = jitter(img, rng)
    enc = processor(text=[text], images=[img], return_tensors="pt")
    if not with_label:
        return enc
    full = rec["label"] + "<|im_end|>\n"
    tok = processor.tokenizer(full, add_special_tokens=False, return_tensors="pt", return_offsets_mapping=True)
    tail = tok.input_ids
    n = tail.shape[1]
    enc["input_ids"] = torch.cat([enc["input_ids"], tail], 1)
    enc["attention_mask"] = torch.cat([enc["attention_mask"], torch.ones(1, n, dtype=enc["attention_mask"].dtype)], 1)
    if "mm_token_type_ids" in enc:
        enc["mm_token_type_ids"] = torch.cat([enc["mm_token_type_ids"],
                                              torch.zeros(1, n, dtype=enc["mm_token_type_ids"].dtype)], 1)
    labels = torch.full_like(enc["input_ids"], -100)
    labels[:, -n:] = tail
    if "spans" in rec:  # 造出来的答案只算信得过的词；[标签长, 标签长+1] 那段是"写完了"，放宽到整个结束符
        end = len(rec["label"])
        spans = [(s, e if s < end else end + len("<|im_end|>")) for s, e in rec["spans"]]
        keep = torch.tensor(token_mask(full, tok.offset_mapping[0].tolist(), spans))
        labels[0, -n:][~keep] = -100
    enc["labels"] = labels
    return enc


def load_model(dtype=torch.bfloat16):
    from transformers import AutoModelForImageTextToText, AutoProcessor
    processor = AutoProcessor.from_pretrained(MODEL)
    model = AutoModelForImageTextToText.from_pretrained(MODEL, dtype=dtype, device_map={"": 0}, attn_implementation="sdpa")
    return processor, model


def latest_ckpt(out):
    cks = sorted(out.glob("ckpt-*"), key=lambda p: int(p.name.split("-")[1]))
    return cks[-1] if cks else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--steps", type=int, default=60)
    ap.add_argument("--save-every", type=int, default=20)
    ap.add_argument("--accum", type=int, default=4)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--warmup", type=int, default=5)
    ap.add_argument("--r", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--stop-at", type=int, default=0)
    ap.add_argument("--keep", type=int, default=2, help="存盘留最新几份，0 = 全留")
    ap.add_argument("--eval-every", type=int, default=0, help="每几步量一次验证集损失（第 0 步也量），0 = 不量")
    ap.add_argument("--train", nargs="+", default=["01_data_prep/datasets/train.jsonl"],
                    help="训练数据文件，可以给几个，合在一起打乱（合成页、单词图、真页）")
    ap.add_argument("--init-adapter", help="从这份存盘训出来的 LoRA 接着训（第二步用；优化器和学习率进度重新开始）")
    ap.add_argument("--jitter", action="store_true", help="训练图每次随机小变形（真页精调用）")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)

    from peft import LoraConfig, get_peft_model, set_peft_model_state_dict
    from safetensors.torch import load_file

    t_load = time.time()
    processor, model = load_model()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(r=a.r, lora_alpha=a.alpha, lora_dropout=0.0, target_modules=TARGET,
                                             task_type="CAUSAL_LM"))
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"模型读好了，{time.time() - t_load:.0f} 秒；要训的参数 {trainable / 1e6:.1f} M", flush=True)

    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / a.warmup) * 0.5 * (1 + math.cos(math.pi * min(s, a.steps) / a.steps)))

    train = [r for p in a.train for r in load_jsonl(ROOT / p)]
    print(f"训练数据 {len(train)} 条（{'、'.join(a.train)}）", flush=True)
    step = 0
    ck = latest_ckpt(out)
    if ck:
        set_peft_model_state_dict(model, load_file(ck / "adapter_model.safetensors"))
        opt.load_state_dict(torch.load(ck / "optimizer.pt", map_location="cuda", weights_only=False))
        sched.load_state_dict(torch.load(ck / "scheduler.pt", weights_only=False))
        st = json.loads((ck / "state.json").read_text(encoding="utf-8"))
        step = st["step"]
        rng = torch.load(ck / "rng.pt", weights_only=False)
        random.setstate(rng["py"])
        torch.set_rng_state(rng["torch"])
        torch.cuda.set_rng_state(rng["cuda"])
        print(f"从 {ck.name} 接着训（第 {step} 步之后）", flush=True)
    else:
        if a.init_adapter:
            set_peft_model_state_dict(model, load_file(ROOT / a.init_adapter / "adapter_model.safetensors"))
            print(f"从 {a.init_adapter} 训出来的 LoRA 接着训", flush=True)
        random.seed(a.seed)
        torch.manual_seed(a.seed)
        (out / "config.json").write_text(json.dumps(vars(a), ensure_ascii=False, indent=1), encoding="utf-8")

    # 数据顺序只由种子定：第 k 个样本 = 第 k // N 轮打乱后的第 k % N 个，接着训时照样算得出来
    def sample(k):
        ep, i = divmod(k, len(train))
        order = list(range(len(train)))
        random.Random(a.seed + ep).shuffle(order)
        return train[order[i]]

    val = load_jsonl(DS / "val.jsonl")

    def val_loss():
        """验证集 70 面的平均损失（按标签词元加权），只算不训。"""
        model.eval()
        tot, n, t = 0.0, 0, time.time()
        with torch.no_grad():
            for rec in val:
                enc = {k: v.to("cuda") for k, v in build(processor, rec, True).items()}
                k = int((enc["labels"] != -100).sum()) - 1  # 模型内部错一位算损失，少一个
                tot += model(**enc).loss.item() * k
                n += k
        model.train()
        m = {"step": step, "val_loss": round(tot / n, 4), "sec": round(time.time() - t, 1), "time": time.strftime("%H:%M:%S")}
        (out / "val_log.jsonl").open("a", encoding="utf-8").write(json.dumps(m) + "\n")
        print(m, flush=True)

    model.train()
    torch.cuda.reset_peak_memory_stats()
    log = open(out / "train_log.jsonl", "a", encoding="utf-8")
    if a.eval_every and step == 0:
        val_loss()
    while step < a.steps:
        t = time.time()
        opt.zero_grad(set_to_none=True)
        tot, ntok = 0.0, 0
        for j in range(a.accum):
            n_seen = step * a.accum + j
            rec = sample(n_seen)
            rng = random.Random(a.seed * 1000003 + n_seen) if a.jitter else None  # 只由种子和第几个样本定，接着训也一样
            enc = {k: v.to("cuda") for k, v in build(processor, rec, True, rng).items()}
            loss = model(**enc).loss
            (loss / a.accum).backward()
            tot += loss.item()
            ntok += enc["input_ids"].shape[1]
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        sched.step()
        step += 1
        m = {"step": step, "loss": round(tot / a.accum, 4), "lr": sched.get_last_lr()[0], "sec": round(time.time() - t, 1),
             "tokens": ntok, "vram_peak_gb": round(torch.cuda.max_memory_reserved() / 2**30, 2), "ram_gb": ram_gb(),
             "time": time.strftime("%H:%M:%S")}
        log.write(json.dumps(m) + "\n")
        log.flush()
        print(m, flush=True)
        if a.stop_at and step >= a.stop_at:
            print(f"--stop-at {a.stop_at}：模拟中途被停，不存盘直接退出", flush=True)
            os._exit(3)
        if step % a.save_every == 0 or step == a.steps:
            d = out / f"ckpt-{step}"
            tmp = out / f"_tmp-{step}"
            shutil.rmtree(tmp, ignore_errors=True)
            model.save_pretrained(tmp)
            torch.save(opt.state_dict(), tmp / "optimizer.pt")
            torch.save(sched.state_dict(), tmp / "scheduler.pt")
            torch.save({"py": random.getstate(), "torch": torch.get_rng_state(), "cuda": torch.cuda.get_rng_state()},
                       tmp / "rng.pt")
            (tmp / "state.json").write_text(json.dumps({"step": step}), encoding="utf-8")
            tmp.rename(d)  # 写完整了才改名，存到一半被停不会留下坏的存盘
            if a.keep:
                for old in sorted(out.glob("ckpt-*"), key=lambda p: int(p.name.split("-")[1]))[:-a.keep]:
                    shutil.rmtree(old)
            print(f"存盘 {d.name}", flush=True)
        if a.eval_every and step % a.eval_every == 0:
            val_loss()
    print("训完", flush=True)


def run_and_exit(fn):
    """报错后进程会卡在退出那一步不走（2026-11-30 试跑卡了 34 分钟占着显卡），所以不管成败都硬退出。"""
    import traceback
    try:
        fn()
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    run_and_exit(main)
