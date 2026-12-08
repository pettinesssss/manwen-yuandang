#!/bin/bash
# 第四轮（只训 9B，Claude 定，制作人 2026-12-03 同意）：从第三轮最好的 r3_s2b/ckpt-400 接着训，
# 数据是照乾隆本造的 2771 面真原档（只算信得过的词）加广禄本 317 面（答案最准，重复三遍）。
# r4 过两遍（约 1860 步），一遍完、两遍完各存一份；r4c 是对照：不加真原档，只拿改对的 317 面再训 400 步，
# 这样分得清是真原档起的作用，还是多训几步、配对改对起的作用。
# 在 Colab 机器的 /content/mt 里跑，由 grab_and_train.sh 用 launch.py 起（RUN_SH=02_train/colab/run_round4.sh）。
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
R=02_train/runs; V=03_ocr_outputs/val_bench; D=01_data_prep/datasets; REAL=$D/train.jsonl; INIT=$R/r3_s2b/ckpt-400
N=$(( ($(cat $D/ql_train.jsonl $REAL $REAL $REAL | wc -l) + 3) / 4 ))   # 过一遍几步

# 第一遍的存盘一出来就打包往回送，机器半路被收走也不全丢
( until [ -d $R/r4/ckpt-$N ]; do sleep 20; done; ship m_r4_1 $R/r4/ckpt-$N/adapter_* ) &
W=$!
python 02_train/train_lora.py --out $R/r4 --train $D/ql_train.jsonl $REAL $REAL $REAL --init-adapter $INIT --jitter \
  --steps $((2 * N)) --lr 1e-4 --warmup 20 --save-every $N --keep 0 --eval-every 155 || { echo "TRAIN_FAILED r4"; kill $W; exit 1; }
wait $W
ship m_r4_2 $R/r4/*.jsonl $R/r4/config.json $R/r4/ckpt-$((2 * N))/adapter_*

ev() {  # ev 结果名 存盘
  python 02_train/eval_lora.py --out $V/$1 --adapter $2
  python scripts/val_score.py $V/$1
  ship t_$1 $V/$1
}
ev r4_2 $R/r4/ckpt-$((2 * N))
ev r4_1 $R/r4/ckpt-$N

python 02_train/train_lora.py --out $R/r4c --train $REAL --init-adapter $INIT --jitter \
  --steps 400 --lr 1e-4 --warmup 10 --save-every 400 --keep 0 --eval-every 100 || echo "TRAIN_FAILED r4c"
ship m_r4c $R/r4c/*.jsonl $R/r4c/config.json $R/r4c/ckpt-400/adapter_*
ev r4c_400 $R/r4c/ckpt-400
cp run.log $R/r4_run.log; ship log_final $R/r4_run.log
echo "ROUND4_DONE"
