#!/bin/bash
# 把 Colab 机器上 ship 出来的结果拉回本机：一块 16M，逐块核校验码，拉过的不重拉，断了再跑就接着拉。
#   wsl -d Ubuntu-24.04 -- bash -lc "bash /mnt/c/manchutrans/02_train/colab/pull.sh [会话名]"
# 拉到 $PULL_DIR（默认 ~/mt_pull），一包齐了就解到项目里，并留一个 <名>.done。
# 训练流程跑完（有 FINISHED）而且全拉完了，就往机器上传 ALL_PULLED，让 launch.py 放手。
S=${1:-c27}; D=${PULL_DIR:-$HOME/mt_pull}; ROOT=/mnt/c/manchutrans
mkdir -p $D; cd $D || exit 1
ls=$(colab ls -s $S /content/out 2>/dev/null) || exit 1
fin=$(echo "$ls" | grep -c FINISHED)   # 先看跑没跑完，再拉，免得漏掉拉的过程中新出的包
left=0
for n in $(echo "$ls" | grep -oE '[A-Za-z0-9_]+\.md5' | sed 's/\.md5$//' | sort -u); do
  [ -f $n.done ] && continue
  [ -s $n.md5 ] || colab download -s $S /content/out/$n.md5 $n.md5 </dev/null >/dev/null 2>&1 || { left=1; rm -f $n.md5; continue; }
  ok=1
  while read -r sum part; do
    for try in 1 2 3; do
      [ "$(md5sum $part 2>/dev/null | cut -d' ' -f1)" = "$sum" ] && continue 2
      colab download -s $S /content/out/$part $part </dev/null >/dev/null 2>&1 || sleep 5
    done
    [ "$(md5sum $part 2>/dev/null | cut -d' ' -f1)" = "$sum" ] || { ok=0; echo "$(date +%T) $part 拉了 3 次都不对"; }
  done < $n.md5
  if [ $ok = 1 ] && cat $n.part* | tar xf - -C $ROOT; then
    rm $n.part*; touch $n.done; echo "$(date +%T) $n 拉回来、解开了"
  else left=1; fi
done
if [ "$fin" -gt 0 ] && [ $left = 0 ]; then
  echo ok > ALL_PULLED; colab upload -s $S ALL_PULLED /content/out/ALL_PULLED >/dev/null 2>&1 && echo "$(date +%T) 全部拉完" || rm ALL_PULLED
fi
