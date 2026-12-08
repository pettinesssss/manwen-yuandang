#!/bin/bash
# 广禄本收尾：合并对照 → 比对 → GPT 看图裁定 → 写回定稿 → 抽查统计 → 重出标签和配对检查页。
# 在 Git Bash 里跑：bash scripts/guanglu_finish.sh   （裁定已做过的页会跳过，可以重复跑）
set -e
cd "$(dirname "$0")/.."
G=01_data_prep/guanglu_ocr

# 1. 对照：每页取一份，本机 27B 优先，其次 Hydrogen，再次 DeepSeek
rm -rf $G/ref && mkdir -p $G/ref
for src in ds hyd q27; do   # 后拷的盖前面的，所以优先级高的放最后
  [ -d $G/$src ] && cp $G/$src/[12]_*.txt $G/ref/ 2>/dev/null || true
done
echo "对照页数：$(ls $G/ref/*.txt | wc -l)"

# 2-3. 比对、裁定
uv run python scripts/ocr_compare.py diff $G/gpt $G/ref $G/disputes.jsonl
uv run python scripts/ocr_compare.py odd $G/gpt $G/disputes_odd.jsonl
uv run python scripts/ocr_judge.py $G/disputes.jsonl $G/rulings.jsonl --workers 3
uv run python scripts/ocr_judge.py $G/disputes_odd.jsonl $G/rulings_odd.jsonl --workers 3
# 第二裁判：agy 的 Hydrogen 低档，同样看图裁一遍；和 GPT 读法不一样的列进 conflicts.jsonl，所在的面不进训练
uv run python scripts/ocr_judge.py $G/disputes_odd.jsonl $G/rulings_odd_hyd.jsonl --workers 3 --agy gemini-4-hydrogen-low
uv run python scripts/ocr_judge.py $G/disputes.jsonl $G/rulings_hyd.jsonl --workers 3 --agy gemini-4-hydrogen-low
uv run python scripts/ocr_compare.py conflicts $G/disputes_odd.jsonl,$G/disputes.jsonl $G/rulings_odd.jsonl,$G/rulings.jsonl $G/rulings_odd_hyd.jsonl,$G/rulings_hyd.jsonl $G/conflicts.jsonl

# 4. 写回定稿（怪字符的裁定排在前面，和普通不一致撞在同一处时以它为准）
uv run python scripts/ocr_compare.py apply $G/gpt $G/disputes_odd.jsonl,$G/disputes.jsonl $G/rulings_odd.jsonl,$G/rulings.jsonl $G/final

# 5. 抽查统计
uv run python scripts/ocr_sample.py stats $G/sample/sample.csv $G/ref $G/disputes.jsonl $G/rulings.jsonl $G/gpt --rulings2 $G/rulings_hyd.jsonl | tee $G/sample/stats.txt

# 6. 标签和配对检查页（两位裁判不一致的面标待查）
uv run python scripts/guanglu_gold.py $G/final $G/notes/notes.jsonl 01_data_prep/gold $G/conflicts.jsonl
uv run python scripts/make_pair_check.py 01_data_prep/gold
