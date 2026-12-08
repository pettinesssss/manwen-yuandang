#!/bin/bash
# 在 WSL 里跑：轮流抢一台 Colab 大卡（默认 G4 → H100），抢到就上传数据、开训，边训边把结果拉回来。
#   bash /mnt/c/manchutrans/02_train/colab/grab_and_train.sh <上传包> <截止时间 如 08:00> ["G4 H100"]
# 机器上跑哪个流程看环境变量 RUN_SH（相对 /content/mt），默认 run_round3.sh。
# 重试办法（参考 Gemini 的建议，具体数是 Claude 按实测定的；每申请一次要等约 3 分钟才回"没空"）：
#   一轮试完，歇 2–3 分钟再加 0–60 秒随机；连续 10 轮没抢到，改歇 5 分钟左右。
#   回的不是"没空"（503 Service Unavailable），而是限流、拒绝、登录出错这类，直接停手、写明原因，不硬顶。
# 显存不到 75G 的卡马上关掉接着抢。训练是同步跑的，这个脚本会一直等到训完、结果拉完才退出。
TAR=$1; UNTIL=$2; GPUS=${3:-"G4 H100"}   # 试的顺序，Gemini 说 G4 最好抢
RUN_SH=${RUN_SH:-02_train/colab/run_round3.sh}
export PULL_DIR=${PULL_DIR:-$HOME/mt_pull}
rm -rf $PULL_DIR
HERE=/mnt/c/manchutrans/02_train/colab
# 一次传 218M 会断（2026-11-30 抢到的 G4 就这样丢了），所以切成 16M 一块传，每块失败重试 3 次，传完在机器上拼回去核对校验码。
PARTS=/tmp/c27_parts; rm -rf $PARTS; mkdir -p $PARTS; split -b 16M -d -a 3 "$TAR" $PARTS/mt.tar.part
SUM=$(md5sum "$TAR" | cut -d' ' -f1)
have_parts() {  # 机器上已有哪些块、校验码多少（断线后接着传，已传好的跳过）
  echo 'import glob,hashlib,os
for f in sorted(glob.glob("/content/mt.tar.part*")): print("PART", os.path.basename(f), hashlib.md5(open(f,"rb").read()).hexdigest())' | colab exec -s $1 2>/dev/null | grep -oE 'PART .*'
}
send_one() {  # $1 = 会话名，$2 = 块
  for try in 1 2 3 4 5 6 7 8; do timeout 300 colab upload -s $1 "$2" /content/$(basename $2) </dev/null >/tmp/c27_up_$(basename $2).log 2>&1 && return 0; sleep $((try * 5)); done
  echo "$(date +%T) $(basename $2) 传了 8 次都失败：$(grep -oE '[A-Za-z]+Error' /tmp/c27_up_$(basename $2).log | tail -1)"; return 1
}
export -f send_one
busy() { colab exec -s $1 --timeout 0 -f $HERE/keep_busy.py </dev/null >/tmp/c27_busy.log 2>&1 & K=$!; }
unbusy() { echo ok > /tmp/UPLOADED; for try in 1 2 3 4 5; do colab upload -s $1 /tmp/UPLOADED /content/UPLOADED >/dev/null 2>&1 && break; sleep 5; done; wait $K; }
from_drive() {  # 云盘同意过了：挂上、拷过来、核校验码
  colab drivemount -s $1 </dev/null 2>&1 | tail -2
  got=$(sed "s/@SIZE@/$(stat -c %s "$TAR")/; s/@NAME@/$(basename "$TAR")/" $HERE/from_drive.py > /tmp/from_drive.py; colab exec -s $1 --timeout 0 -f /tmp/from_drive.py </dev/null 2>&1 | tail -1)
  [ "$got" = "$SUM" ] || { echo "$(date +%T) 云盘那份不能用：${got:0:200}"; return 1; }
  echo "$(date +%T) 从云盘拷好了"
}
# 两条路并着走（制作人 2026-12-03 定）：一抢到就直接上传（同时 4 块），同时给出云盘同意网址；
# 制作人点了就改从云盘拷，没点就等直接上传传完。传的时候机器上一直跑着 keep_busy.py，免得被当闲置收走。
upload_parts() {  # $1 = 会话名
  have=$(have_parts $1); todo=""
  for p in $PARTS/*; do echo "$have" | grep -q "PART $(basename $p) $(md5sum $p | cut -d' ' -f1)" || todo="$todo $p"; done
  echo "$(date +%T) 共 $(ls $PARTS | wc -l) 块，还要传 $(echo $todo | wc -w) 块"
  busy $1
  rm -f /tmp/c27_up.rc
  setsid bash -c "echo $todo | xargs -r -n1 -P4 bash -c 'send_one $1 \$0'; echo \$? > /tmp/c27_up.rc" &
  U=$!
  setsid $HOME/.local/share/uv/tools/google-colab-cli/bin/python $HERE/drive_wait.py $1 &
  T=$!
  while [ ! -f /tmp/c27_up.rc ]; do
    sleep 5
    if [ -n "$T" ] && ! kill -0 $T 2>/dev/null; then
      wait $T; trc=$?; T=""
      if [ $trc = 0 ]; then
        unbusy $1
        from_drive $1 && { kill -- -$U 2>/dev/null; return 0; }
        busy $1
      fi
    fi
  done
  [ -n "$T" ] && kill -- -$T 2>/dev/null
  unbusy $1
  [ "$(cat /tmp/c27_up.rc)" = 0 ] || return 1
  got=$(printf 'import subprocess\nprint(subprocess.run("cat /content/mt.tar.part* > /content/mt.tar && md5sum /content/mt.tar", shell=True, capture_output=True, text=True).stdout.split()[0])\n' | colab exec -s $1 --timeout 0 2>&1 | tail -1)
  [ "$got" = "$SUM" ] || { echo "$(date +%T) 拼回去校验码不对：${got:0:200}"; return 1; }
}
end=$(date -d "$UNTIL" +%s); [ $end -le $(date +%s) ] && end=$(date -d "tomorrow $UNTIL" +%s)
fails=0
while [ $(date +%s) -lt $end ]; do
  for g in $GPUS; do
    # REUSE=1：c27 这台机器还开着就接着用，不另外抢
    if { [ -n "$REUSE" ] || colab new -s c27 --gpu $g >/tmp/c27_new.log 2>&1; } && ! colab status -s c27 2>&1 | grep -q 'not found'; then
      REUSE=
      mem=$(echo 'import torch;print(torch.cuda.get_device_properties(0).total_memory//2**30, torch.cuda.get_device_name(0))' | colab exec -s c27 2>&1 | tail -1)
      echo "$(date +%T) 抢到 $g：$mem"
      [ "${mem%% *}" -ge 75 ] 2>/dev/null || { echo "$(date +%T) 显存不够，关掉"; colab stop -s c27; continue; }
      colab usage | head -1
      upload_parts c27 || upload_parts c27 || { echo "$(date +%T) 上传两遍都失败，关机"; colab stop -s c27; exit 2; }
      echo "$(date +%T) 上传好了，开训 $RUN_SH"
      # 本机要一直挂着连接，不然 Colab 当它闲着、二十来分钟就收回机器（2026-12-01 训到第 214 步被收走过），所以 --timeout 0。
      # 旁边每 2 分钟拉一次日志和新出的结果；训完 launch.py 会等到结果全拉完才放手。
      ( while true; do sleep 120; QUIET=1 bash $HERE/peek.sh >/dev/null 2>&1; bash $HERE/pull.sh c27; [ -f $PULL_DIR/ALL_PULLED ] && break; done ) &
      W=$!
      colab exec -s c27 --timeout 0 --env RUN_SH=$RUN_SH -f $HERE/launch.py
      echo "$(date +%T) exec 返回了"
      kill $W 2>/dev/null; wait $W 2>/dev/null
      QUIET=1 bash $HERE/peek.sh
      for i in 1 2 3 4 5; do [ -f $PULL_DIR/ALL_PULLED ] && break; bash $HERE/pull.sh c27; sleep 20; done
      colab stop -s c27
      colab usage
      [ -f $PULL_DIR/ALL_PULLED ] && { echo "$(date +%T) 训完，结果都在本机"; exit 0; }
      echo "$(date +%T) 没跑完或没拉全，看 02_train/runs/remote/run.log；已拉回的：$(ls $PULL_DIR/*.done 2>/dev/null | xargs -n1 basename | tr '\n' ' ')"
      exit 4
    fi
    why=$(grep -v '^\s*[│╭╰]' /tmp/c27_new.log | grep -v '^\s*$' | tail -1)
    echo "$(date +%T) $g 没抢到：$why"
    if ! grep -q "Service Unavailable" /tmp/c27_new.log; then
      echo "$(date +%T) 回的不是\"没空\"，停手。完整报错："
      grep -v '^\s*[│╭╰]' /tmp/c27_new.log | tail -5
      exit 3
    fi
  done
  fails=$((fails + 1))
  if [ $fails -ge 10 ]; then nap=$((270 + RANDOM % 61)); else nap=$((120 + RANDOM % 61 + RANDOM % 61)); fi
  sleep $nap
done
echo "到 $UNTIL 还没抢到，停手"
exit 1
