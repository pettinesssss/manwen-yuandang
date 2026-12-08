# 上传期间在 Colab 机器上占着跑：二十来分钟没有活在跑，机器就被当闲置收走（2026-12-03 传 2G 传到一半丢过一台）。
# 本机传完会放一个 /content/UPLOADED，看到就退出；最多占 2 小时。
import os, time
for _ in range(1440):
    if os.path.exists("/content/UPLOADED"):
        os.remove("/content/UPLOADED")
        break
    print(".", end="", flush=True)
    time.sleep(5)
