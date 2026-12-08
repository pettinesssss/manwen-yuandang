#!/bin/bash
# 路线 C：Colab H100 上训 Qwen3.8-27B，训法和本机 9B 夜训一模一样（400 步、学习率 2e-4、每步 4 面）。
# 在 Colab 机器上的 /content/mt 里后台跑（见 02_train/colab/说明.md）。每步都写日志，做完写 DONE。
set -x
cd /content/mt
export HF_HUB_DISABLE_TELEMETRY=1 PYTHONUTF8=1
if [ ! -f /content/.deps_ok ]; then
  pip install -q "transformers==5.22.2" peft accelerate flash-linear-attention 2>&1 | tail -3
  pip install -q causal-conv1d --no-build-isolation 2>&1 | tail -3 || echo "causal-conv1d 装不上，用慢写法（只影响一小部分）"
  # Colab 自带的 torchao 0.10 太老，peft 一加载 LoRA 就报错（2026-12-01 踩过）；用不到它，卸掉
  pip uninstall -y torchao 2>&1 | tail -1
  touch /content/.deps_ok
fi
python -c "import torch,transformers,peft;print(torch.__version__,transformers.__version__,peft.__version__,torch.cuda.get_device_name(0))"
[ -f /content/models/Qwen3.8-27B/config.json ] || hf download Qwen/Qwen3.8-27B --local-dir /content/models/Qwen3.8-27B
export MODEL_DIR=/content/models/Qwen3.8-27B
R=02_train/runs/c27_night
python 02_train/train_lora.py --out $R --steps 400 --lr 2e-4 --warmup 20 --save-every 50 --keep 0 --eval-every 100 || { echo TRAIN_FAILED; exit 1; }
for s in 200 400; do
  python 02_train/eval_lora.py --out 03_ocr_outputs/val_bench/c27_night$s --adapter $R/ckpt-$s
done
python scripts/val_score.py 03_ocr_outputs/val_bench/c27_night200 03_ocr_outputs/val_bench/c27_night400
# 结果打成一个包给本机下载：认字结果、训练记录、第 200/400 步训出来的部分（只要 LoRA 权重，不要优化器）
tar cf /content/results.tar 03_ocr_outputs/val_bench/c27_night200 03_ocr_outputs/val_bench/c27_night400 \
  $R/train_log.jsonl $R/val_log.jsonl $R/config.json $R/ckpt-200/adapter_* $R/ckpt-400/adapter_* run.log
touch DONE
