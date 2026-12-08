#!/bin/bash
# 把 Colab 机器上的训练日志和记录拉回本机看（不打断训练）。
#   wsl -d Ubuntu-24.04 -- bash -lc "bash /mnt/c/manchutrans/02_train/colab/peek.sh"
# 拉到 C:\manchutrans\02_train\runs\remote\ 下：run.log，和每个训练（RUNS 里列的）的 train_log、val_log。
D=/mnt/c/manchutrans/02_train/runs/remote
RUNS=${RUNS:-"r3_s1 r3_s2a r3_s2b"}
mkdir -p $D
colab download -s c27 /content/mt/run.log $D/run.log >/dev/null 2>&1 || echo "run.log 拉不下来"
for r in $RUNS; do
  mkdir -p $D/$r
  for f in train_log.jsonl val_log.jsonl; do
    colab download -s c27 /content/mt/02_train/runs/$r/$f $D/$r/$f >/dev/null 2>&1
  done
done
[ -n "$QUIET" ] || colab usage | head -2
