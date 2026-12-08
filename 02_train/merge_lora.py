"""把训出来的 LoRA 合进 Qwen3.5-9B，存成完整的 HF 模型目录（给 llama.cpp 转格式用）。

用法：python 02_train/merge_lora.py <存盘目录> <输出目录>
在 CPU 上合（bf16，约占 20G 内存），不占显卡。分词器、对话模板、看图预处理的配置一起拷过去。
"""
import shutil
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_lora import MODEL, ROOT, run_and_exit  # noqa: E402


def main():
    from peft import PeftModel
    from transformers import AutoModelForImageTextToText
    ck, out = ROOT / sys.argv[1], ROOT / sys.argv[2]
    model = AutoModelForImageTextToText.from_pretrained(MODEL, dtype=torch.bfloat16, device_map={"": "cpu"})
    model = PeftModel.from_pretrained(model, ck).merge_and_unload()
    shutil.rmtree(out, ignore_errors=True)
    model.save_pretrained(out, max_shard_size="5GB")
    for f in MODEL.iterdir():  # 配置类文件照原版拷（权重和 config.json 用合并后新存的）
        if f.is_file() and not f.name.startswith("model.safetensors") and f.name != "config.json" \
                and f.suffix in (".json", ".jinja", ".txt") and not (out / f.name).exists():
            shutil.copy2(f, out / f.name)
    print(f"合好了：{out}", flush=True)


if __name__ == "__main__":
    run_and_exit(main)
