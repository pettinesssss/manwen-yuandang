#!/bin/bash
# 用 LM Studio 里的模型认验证集 70 面并打分。经显卡排队跑：
#   python ~/.gpu/gpu_run.py --name 满文压缩版认验证集 -- bash 02_train/run_lms_bench.sh
#   python ~/.gpu/gpu_run.py --name 满文9B认验证集 -- bash 02_train/run_lms_bench.sh a_base:a-base
# 参数是"结果简称:LM Studio 模型名"，可以给几个；不给就是两个压缩版。
# 加载、认字、卸载一条做完；断了重跑会跳过已认的面。结果在 03_ocr_outputs/val_bench/<简称>/。
set -u
cd "$(dirname "$0")/.."
LMS="$HOME/.lmstudio/bin/lms.exe"
OUT=03_ocr_outputs/val_bench
mkdir -p $OUT
PAIRS=("$@")
[ ${#PAIRS[@]} -eq 0 ] && PAIRS=("q27:qwen/qwen3.8-27b" "q35a3b:huihui-qwen3.6-35b-a3b-abliterated-mtp")

cleanup() { "$LMS" unload --all; "$LMS" server stop; }
trap cleanup EXIT

"$LMS" server start
names=()
for pair in "${PAIRS[@]}"; do
  name=${pair%%:*}; model=${pair#*:}
  names+=("$OUT/$name")
  mkdir -p $OUT/$name
  "$LMS" unload --all
  .venv/Scripts/python.exe scripts/res_watch.py $OUT/$name/res.json 'LM ?Studio|lms|llama' &
  W=$!
  sleep 20   # 先记一次显存底数
  t0=$(date +%s)
  "$LMS" load "$model" --gpu max --context-length 16384 -y || { echo "加载 $model 失败"; kill $W; continue; }
  t1=$(date +%s)
  uv run python scripts/val_lms.py "$model" $OUT/$name
  t2=$(date +%s)
  kill $W
  echo "{\"load_seconds\": $((t1 - t0)), \"run_seconds\": $((t2 - t1))}" > $OUT/$name/time.json
  "$LMS" unload --all
done
uv run python scripts/val_score.py "${names[@]}"
