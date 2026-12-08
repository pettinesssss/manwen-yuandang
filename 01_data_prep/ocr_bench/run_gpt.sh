#!/bin/bash
# 3 页交给 Codex（GPT Sol 中档）只读识别，图直接喂进去
cd /c/manchutrans
B=01_data_prep/ocr_bench
P="The attached image is the page. Do not read, run or modify anything; answer from the image only.
$(cat $B/agy_prompt.txt)"
for s in 1_040 2_109 2_150; do
  [ -s $B/gpt_sol/$s.txt ] && continue
  t0=$(date +%s)
  codex exec --sandbox read-only --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=medium \
    -i $B/img/${s}_0.png -o $B/gpt_sol/$s.txt "$P" > $B/gpt_sol/$s.log 2>&1 < /dev/null
  echo "$s $(( $(date +%s) - t0 ))s" >> $B/gpt_sol/time.log
done
