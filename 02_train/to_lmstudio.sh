#!/bin/bash
# 把 Qwen3.5-9B（原版或合了 LoRA 的）转成 LM Studio 能用的格式，放进 LM Studio 的模型目录。不占显卡。
#   bash 02_train/to_lmstudio.sh base  a-base                       原版 9B
#   bash 02_train/to_lmstudio.sh 02_train/runs/a_smoke/ckpt-60 a-lora60   合进 LoRA 再转
# 文字部分转成 Q8_0（8 位，和原版差得很少），看图部分转成 f16（Claude 定）。
# 出来在 ~/.lmstudio/models/manchutrans/<名字>/，LM Studio 里的模型名就是 <名字>（以 lms ls 为准）。
set -eu
cd "$(dirname "$0")/.."
PY=~/.venvs/manchu-train/Scripts/python.exe
CONV=~/tools/llama.cpp/convert_hf_to_gguf.py
CK=$1; NAME=$2
DST="$HOME/.lmstudio/models/manchutrans/$NAME"
# 合并后存的模型没有"一次多猜几个字"那一层（MTP），转换时不去掉的话 LM Studio 载入到一半就崩（2026-11-30 踩过）。
# 这一层只用来提速，不影响认出来的字。原版带着这一层，照原样转。
NOMTP=--no-mtp
if [ "$CK" = base ]; then
  SRC=~/models/Qwen3.5-9B
  NOMTP=
else
  SRC=02_train/runs/merged_$NAME
  $PY 02_train/merge_lora.py "$CK" "$SRC"
fi
mkdir -p "$DST"
$PY $CONV "$SRC" $NOMTP --outtype q8_0 --outfile "$DST/$NAME-Q8_0.gguf"
$PY $CONV "$SRC" --mmproj --outtype f16 --outfile "$DST/mmproj-$NAME-f16.gguf"
[ "$CK" = base ] || rm -rf "$SRC"   # 合并后的完整模型 19G，转完就删
ls -la "$DST"
