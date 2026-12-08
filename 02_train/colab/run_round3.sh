#!/bin/bash
# 第三轮（只训 9B）：第二版合成页 + 真实单词图教认字形，再用广禄本 315 面真页精调。
# 在 Colab 机器的 /content/mt 里跑（grab_and_train.sh 用 launch.py 起）。
# 数（Claude 定）：第一步和第二轮一样，各过一遍、学习率 2e-4。第二步分两种都试：
#   s2a：和第二轮一模一样（200 步、学习率 1e-4、图不变形），看换合成页值多少；
#   s2b：400 步、每次把真页随机小变形（--jitter），看多训几遍会不会再好。
# 每出一样结果就用 ship 打包切块放到 /content/out，本机边训边拉（pull.sh），先拉识别结果，再拉模型。
set -x
cd /content/mt
export HF_HUB_DISABLE_TELEMETRY=1 PYTHONUTF8=1
if [ ! -f /content/.deps_ok ]; then
  pip install -q "transformers==5.22.2" peft accelerate flash-linear-attention 2>&1 | tail -3
  pip install -q causal-conv1d --no-build-isolation 2>&1 | tail -3 || echo "causal-conv1d 装不上，用慢写法"
  pip uninstall -y torchao 2>&1 | tail -1   # Colab 自带的太老，peft 一加载 LoRA 就报错
  touch /content/.deps_ok
fi
mkdir -p /content/out
ship() {  # ship 名字 文件...：打包、切 16M 一块，校验码清单最后写（本机看到清单才开始拉）
  local n=$1; shift
  tar cf /content/$n.tar "$@" && split -b 16M -d -a 3 /content/$n.tar /content/out/$n.part \
    && (cd /content/out && md5sum $n.part* > /content/$n.md5 && mv /content/$n.md5 /content/out/$n.md5) && rm /content/$n.tar
}
export MODEL_DIR=/content/models/Qwen3.5-9B
[ -f $MODEL_DIR/config.json ] || hf download Qwen/Qwen3.5-9B --local-dir $MODEL_DIR
S1DATA="01_data_prep/synth/v2/synth.jsonl 01_data_prep/synth/words/words.jsonl"
S1=$(( ($(cat $S1DATA | wc -l) + 3) / 4 ))
R=02_train/runs; V=03_ocr_outputs/val_bench; REAL=01_data_prep/datasets/train.jsonl

python 02_train/train_lora.py --out $R/r3_s1 --train $S1DATA --steps $S1 --lr 2e-4 --warmup 50 \
  --save-every 250 --keep 1 --eval-every 500 || { echo "TRAIN_FAILED s1"; exit 1; }
ship m_s1 $R/r3_s1/*.jsonl $R/r3_s1/config.json $R/r3_s1/ckpt-$S1/adapter_*

python 02_train/train_lora.py --out $R/r3_s2a --train $REAL --init-adapter $R/r3_s1/ckpt-$S1 \
  --steps 200 --lr 1e-4 --warmup 10 --save-every 100 --keep 0 --eval-every 50 || echo "TRAIN_FAILED s2a"
python 02_train/train_lora.py --out $R/r3_s2b --train $REAL --init-adapter $R/r3_s1/ckpt-$S1 --jitter \
  --steps 400 --lr 1e-4 --warmup 10 --save-every 100 --keep 0 --eval-every 50 || echo "TRAIN_FAILED s2b"
ship logs $R/r3_s2*/*.jsonl $R/r3_s2*/config.json

ev() {  # ev 结果名 存盘
  python 02_train/eval_lora.py --out $V/$1 --adapter $2
  python scripts/val_score.py $V/$1
  ship t_$1 $V/$1
}
ev r3_s2a_200 $R/r3_s2a/ckpt-200
ship m_s2a_200 $R/r3_s2a/ckpt-200/adapter_*
ev r3_s2b_400 $R/r3_s2b/ckpt-400
ship m_s2b_400 $R/r3_s2b/ckpt-400/adapter_*
ev r3_s2b_200 $R/r3_s2b/ckpt-200
ship m_s2b_200 $R/r3_s2b/ckpt-200/adapter_*
ev r3_s1 $R/r3_s1/ckpt-$S1
cp run.log $R/r3_run.log; ship log_final $R/r3_run.log
echo "ROUND3_DONE"
