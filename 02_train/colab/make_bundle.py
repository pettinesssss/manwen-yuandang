"""打 Colab 上传包：脚本 + 这一轮要的训练/验证数据和图，路径保持相对项目根目录。

用法：uv run python 02_train/colab/make_bundle.py <输出.tar> [轮次，默认 4]
第三轮：真页 + 第二版合成页 + 真实单词图；第四轮：真页 + 照乾隆本造的真原档 + 接着训的那份存盘；第五轮同第四轮，存盘换 r4/ckpt-1862，另带留着不训的 230 页去认。
"""
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CODE = ["02_train/train_lora.py", "02_train/span_mask.py", "02_train/eval_lora.py", "scripts/val_score.py", "scripts/ocr_score.py"]
REAL = ["01_data_prep/datasets/train.jsonl", "01_data_prep/datasets/val.jsonl"]
CK = "02_train/runs/r3_s2b/ckpt-400/"
CK4 = "02_train/runs/r4/ckpt-1862/"
ROUNDS = {  # 轮次: (流程脚本, 数据, 别的文件)
    "3": ("02_train/colab/run_round3.sh", REAL + ["01_data_prep/synth/v2/synth.jsonl", "01_data_prep/synth/words/words.jsonl"], []),
    "4": ("02_train/colab/run_round4.sh", REAL + ["01_data_prep/datasets/ql_train.jsonl"],
          [CK + "adapter_config.json", CK + "adapter_model.safetensors"]),
    "5": ("02_train/colab/run_round5.sh", REAL + ["01_data_prep/datasets/ql_train.jsonl", "01_data_prep/datasets/ql_hold.jsonl"],
          [CK4 + "adapter_config.json", CK4 + "adapter_model.safetensors"]),
}


def main():
    out = Path(sys.argv[1])
    run, data, extra = ROUNDS[sys.argv[2] if len(sys.argv) > 2 else "4"]
    files = CODE + [run] + data + extra
    for d in data:
        files += [json.loads(l)["image"] for l in (ROOT / d).read_text(encoding="utf-8").splitlines() if l.strip()]
    missing = [f for f in files if not (ROOT / f).exists()]
    if missing:
        sys.exit(f"缺 {len(missing)} 个文件，比如 {missing[:3]}")
    with tarfile.open(out, "w") as t:
        for f in files:
            t.add(ROOT / f, arcname=f)
    print(len(files), "个文件", round(out.stat().st_size / 2**20), "M")


if __name__ == "__main__":
    main()
