#!/bin/bash
# 加载模型、认一批页、卸载，一条做完。经显卡排队跑：
#   python ~/.gpu/gpu_run.py --name 满文认第3册 -- bash 02_train/run_book_ocr.sh r3-s2b-400 03_ocr_outputs/book_r3 --vol 3
# 参数照 scripts/book_ocr.py。断了重跑接着认。别用 --workers 4：12-02 实测每来一页就整体卡约两分钟，8 页用了 16 分钟。
set -u
cd "$(dirname "$0")/.."
LMS="$HOME/.lmstudio/bin/lms.exe"
trap '"$LMS" unload --all; "$LMS" server stop' EXIT
"$LMS" server start
"$LMS" unload --all
"$LMS" load "$1" --gpu max --context-length 16384 -y || { echo "加载 $1 失败"; exit 1; }
PYTHONUTF8=1 uv run python scripts/book_ocr.py "$@"
