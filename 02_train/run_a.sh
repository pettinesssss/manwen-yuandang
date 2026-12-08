#!/bin/bash
# 路线 A（Qwen3.5-9B LoRA）本机跑。经显卡排队：
#   python ~/.gpu/gpu_run.py --name 满文路线A试跑 --mem-gb 24 -- bash 02_train/run_a.sh probe
#   python ~/.gpu/gpu_run.py --name 满文路线A训练 --mem-gb 24 -- bash 02_train/run_a.sh train 60
#   python ~/.gpu/gpu_run.py --name 满文路线A认字 --mem-gb 24 -- bash 02_train/run_a.sh eval 02_train/runs/a_smoke/ckpt-60 a_lora60
# probe：训 2 步、认 2 面，看跑不跑得通、多快、占多少。
# train N：训 N 步，第 15 步故意停一次（不存盘），再从第 10 步的存盘接着训完，验证断点续训。
# eval 存盘 名字：拿存盘认验证集 70 面并打分；存盘写 base 就是不训练的原版 9B。
set -u
cd "$(dirname "$0")/.."
PY=~/.venvs/manchu-train/Scripts/python.exe
export HIP_VISIBLE_DEVICES=1            # 只露出 R9700（0 号是核显）
export TORCH_BLAS_PREFER_HIPBLASLT=0 ROCBLAS_USE_HIPBLASLT=0
export HF_HUB_OFFLINE=1 PYTHONUTF8=1
OUT=03_ocr_outputs/val_bench

watch() { .venv/Scripts/python.exe scripts/res_watch.py "$1" 'manchu-train-none' & W=$!; sleep 16; }

case "$1" in
probe)
  rm -rf 02_train/runs/a_probe $OUT/a_probe
  watch 02_train/runs/a_probe_res.json
  $PY 02_train/train_lora.py --out 02_train/runs/a_probe --steps 2 --save-every 2 --accum 1 --warmup 1 || { kill $W; exit 1; }
  $PY 02_train/eval_lora.py --out $OUT/a_probe --adapter 02_train/runs/a_probe/ckpt-2 --limit 2 --max-new 300
  kill $W
  ;;
train)
  N=${2:-60}
  R=02_train/runs/a_smoke
  watch 02_train/runs/a_smoke_res.json
  t0=$(date +%s)
  $PY 02_train/train_lora.py --out $R --steps $N --save-every 10 --stop-at 15
  echo "第一段退出码 $?（3 = 按计划在第 15 步停下）"
  $PY 02_train/train_lora.py --out $R --steps $N --save-every 10
  rc=$?
  echo "{\"train_seconds\": $(( $(date +%s) - t0 ))}" > $R/time.json
  kill $W
  exit $rc
  ;;
night)
  # 夜里长训（Claude 定）：400 步（约 5 轮），学习率 2e-4、预热 20 步，每 50 步存盘全留，每 100 步量验证集损失；
  # 训完把第 200、400 步的存盘转成 LM Studio 格式各认 70 面。
  R=02_train/runs/a_night
  watch 02_train/runs/a_night_res.json
  t0=$(date +%s)
  $PY 02_train/train_lora.py --out $R --steps 400 --lr 2e-4 --warmup 20 --save-every 50 --keep 0 --eval-every 100
  rc=$?
  echo "{\"train_seconds\": $(( $(date +%s) - t0 ))}" > $R/time.json
  kill $W
  [ $rc -eq 0 ] || exit $rc
  for s in 200 400; do
    bash 02_train/to_lmstudio.sh $R/ckpt-$s a-night$s || exit 1
  done
  bash 02_train/run_lms_bench.sh a_lora60:a-lora60 a_night200:a-night200 a_night400:a-night400
  ;;
eval)
  CK=$2; NAME=$3
  watch $OUT/${NAME}_res.json
  t0=$(date +%s)
  if [ "$CK" = base ]; then $PY 02_train/eval_lora.py --out $OUT/$NAME; else $PY 02_train/eval_lora.py --out $OUT/$NAME --adapter $CK; fi
  rc=$?
  echo "{\"run_seconds\": $(( $(date +%s) - t0 ))}" > $OUT/$NAME/time.json
  kill $W
  uv run python scripts/val_score.py $OUT/$NAME
  exit $rc
  ;;
esac
