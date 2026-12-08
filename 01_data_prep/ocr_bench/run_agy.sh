#!/bin/bash
# 3 页交给 agy Orchestrator 只读识别，每页一次调用
cd /c/manchutrans
B=01_data_prep/ocr_bench
P=$(cat $B/agy_prompt.txt)
for s in 1_040 2_109 2_150; do
  [ -s $B/agy_orch/$s.txt ] && continue
  t0=$(date +%s)
  agy -p "Look at the image file C:/manchutrans/$B/img/${s}_0.png (open and view it). Do not read or modify any other file.
$P" --model gemini-pro-orchestrator --mode plan --print-timeout 900s > $B/agy_orch/$s.raw 2>&1
  echo "$s $(( $(date +%s) - t0 ))s" >> $B/agy_orch/time.log
done
