#!/bin/bash
# 第五轮（只训 9B，Claude 定，制作人 2026-12-04 同意）：从第四轮最好的 r4/ckpt-1862 接着训，
# 数据是用第四轮全书稿照乾隆本重造的 3189 面真原档（只算信得过的词）加广禄本 317 面（重复三遍）。
# 只过一遍（新答案里照乾隆本改过的词只有 1.3%，多半是模型本来就认对的，过两遍更容易学死它自己的读法），半遍也存一份。
# 训完在同一台机器上认：验证集 70 面（半遍、一遍各一次），留着不训的 230 页（第四轮、第五轮两份都认，同一种认法才好比）。
# 在 Colab 机器的 /content/mt 里跑，由 grab_and_train.sh 用 launch.py 起（RUN_SH=02_train/colab/run_round5.sh）。
set -x
cd /content/mt
export HF_HUB_DISABLE_TELEMETRY=1 PYTHONUTF8=1
if [ ! -f /content/.deps_ok ]; then
  pip install -q "transformers==5.22.2" peft accelerate flash-linear-attention 2>&1 | tail -3
  pip install -q causal-conv1d --no-build-isolation 2>&1 | tail -3 || echo "causal-conv1d 装不上，用慢写法"
  pip uninstall -y torchao 2>&1 | tail -1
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
R=02_train/runs; V=03_ocr_outputs/val_bench; O=03_ocr_outputs; D=01_data_prep/datasets; REAL=$D/train.jsonl; INIT=$R/r4/ckpt-1862
N=$(( ($(cat $D/ql_train.jsonl $REAL $REAL $REAL | wc -l) + 3) / 4 ))   # 过一遍几步
H=$(( (N + 1) / 2 ))

# 半遍的存盘一出来就打包往回送，机器半路被收走也不全丢
( until [ -d $R/r5/ckpt-$H ]; do sleep 20; done; ship m_r5_h $R/r5/ckpt-$H/adapter_* ) &
W=$!
python 02_train/train_lora.py --out $R/r5 --train $D/ql_train.jsonl $REAL $REAL $REAL --init-adapter $INIT --jitter \
  --steps $((2 * H)) --lr 1e-4 --warmup 20 --save-every $H --keep 0 --eval-every 155 || { echo "TRAIN_FAILED r5"; kill $W; exit 1; }
wait $W
ship m_r5_1 $R/r5/*.jsonl $R/r5/config.json $R/r5/ckpt-$((2 * H))/adapter_*

ev() {  # ev 结果名 存盘
  python 02_train/eval_lora.py --out $V/$1 --adapter $2
  python scripts/val_score.py $V/$1
  ship t_$1 $V/$1
}
hold() {  # hold 结果名 存盘
  python 02_train/eval_lora.py --out $O/$1 --adapter $2 --data $D/ql_hold.jsonl
  ship t_$1 $O/$1
}
ev r5_1 $R/r5/ckpt-$((2 * H))
ev r5_h $R/r5/ckpt-$H
hold hold_r5_1_bf16 $R/r5/ckpt-$((2 * H))
hold hold_r4_2_bf16 $INIT
hold hold_r5_h_bf16 $R/r5/ckpt-$H
cp run.log $R/r5_run.log; ship log_final $R/r5_run.log
echo "ROUND5_DONE"
