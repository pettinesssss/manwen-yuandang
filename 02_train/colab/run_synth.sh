#!/bin/bash
# （这是 2026-12-01 第二轮用过的流程，留作记录。现在的打包、抢卡、拉结果脚本配的是 run_round3.sh，要重跑这一份得照它的 ship 写法改。）
# 路线 A/C 第二轮：先用合成页 + 真实单词图教认字形（第一步），再用广禄本 315 面真页精调（第二步）。
# 在 Colab 机器的 /content/mt 里跑（grab_and_train.sh 用 launch.py 起）。先 9B 后 27B，每个模型做完打一个结果包。
# 数（Claude 定）：第一步把合成页和单词图各过一遍，学习率 2e-4；第二步 200 步，学习率 1e-4（上一轮两个模型都在第 200 步最好）。
set -x
cd /content/mt
export HF_HUB_DISABLE_TELEMETRY=1 PYTHONUTF8=1
if [ ! -f /content/.deps_ok ]; then
  pip install -q "transformers==5.22.2" peft accelerate flash-linear-attention 2>&1 | tail -3
  pip install -q causal-conv1d --no-build-isolation 2>&1 | tail -3 || echo "causal-conv1d 装不上，用慢写法"
  pip uninstall -y torchao 2>&1 | tail -1   # Colab 自带的太老，peft 一加载 LoRA 就报错
  touch /content/.deps_ok
fi
S1DATA="01_data_prep/synth/v1/synth.jsonl 01_data_prep/synth/words/words.jsonl"
N=$(cat $S1DATA | wc -l); S1=$(( (N + 3) / 4 ))
MODELS=${MODELS:-"c9 c27"}   # 只训哪几个（抢到 40G 的 A100 时只训 c9）
for spec in "c9 Qwen/Qwen3.5-9B" "c27 Qwen/Qwen3.8-27B"; do
  set -- $spec; T=$1; REPO=$2
  case " $MODELS " in *" $T "*) ;; *) continue ;; esac
  export MODEL_DIR=/content/models/${REPO#*/}
  [ -f $MODEL_DIR/config.json ] || hf download $REPO --local-dir $MODEL_DIR
  R1=02_train/runs/${T}_s1; R2=02_train/runs/${T}_s2; V=03_ocr_outputs/val_bench
  python 02_train/train_lora.py --out $R1 --train $S1DATA --steps $S1 --lr 2e-4 --warmup 50 \
    --save-every 250 --keep 2 --eval-every 500 || { echo "TRAIN_FAILED $T s1"; continue; }
  python 02_train/train_lora.py --out $R2 --train 01_data_prep/datasets/train.jsonl --init-adapter $R1/ckpt-$S1 \
    --steps 200 --lr 1e-4 --warmup 10 --save-every 50 --keep 0 --eval-every 50 || echo "TRAIN_FAILED $T s2"
  python 02_train/eval_lora.py --out $V/${T}_s1 --adapter $R1/ckpt-$S1
  for s in 100 200; do python 02_train/eval_lora.py --out $V/${T}_s2_$s --adapter $R2/ckpt-$s; done
  python scripts/val_score.py $V/${T}_s1 $V/${T}_s2_100 $V/${T}_s2_200
  tar cf /content/results_$T.tar $V/${T}_s1 $V/${T}_s2_100 $V/${T}_s2_200 \
    $R1/*.jsonl $R1/config.json $R1/ckpt-$S1/adapter_* $R2/*.jsonl $R2/config.json $R2/ckpt-*/adapter_* run.log
  echo "RESULTS_READY $T"
done
touch DONE
