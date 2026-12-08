# 在 Colab 机器上跑（colab exec -f 发过去）：解包，然后同步跑训练流程，日志写 /content/mt/run.log。
# 跑哪个流程看环境变量 RUN_SH（colab exec --env RUN_SH=...），默认 run_round3.sh。
# 同步跑是为了让 Colab 一直认为这台机器在忙；本机那边要用 --timeout 0 一直连着，不然机器会被当闲置收走。
import glob, os, subprocess, tarfile, time
os.makedirs("/content/mt", exist_ok=True)
if not os.path.exists("/content/mt/02_train/train_lora.py"):
    tarfile.open("/content/mt.tar").extractall("/content/mt")
run = os.environ.get("RUN_SH", "02_train/colab/run_round3.sh")
with open("/content/mt/run.log", "a") as log:
    rc = subprocess.run(["bash", run], cwd="/content/mt", stdout=log, stderr=subprocess.STDOUT).returncode
print(run, "退出码", rc, flush=True)
# 流程里用 ship 打好的结果在 /content/out；本机拉完会传一个 ALL_PULLED 上来。没拉完就再等，最多 60 分钟（一放手机器就可能被收走）。
os.makedirs("/content/out", exist_ok=True)
open("/content/out/FINISHED", "w").write(str(rc))
for _ in range(360):
    if not glob.glob("/content/out/*.md5") or os.path.exists("/content/out/ALL_PULLED"):
        break
    time.sleep(10)
print("结果拉完了" if os.path.exists("/content/out/ALL_PULLED") else "没等到结果拉完")
