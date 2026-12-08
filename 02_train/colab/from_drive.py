# 在 Colab 机器上跑：把云盘 manchutrans_colab/ 里的上传包拷到 /content/mt.tar，最后一行打印校验码。
# 云盘那份可能还在从制作人电脑往上传，大小不对就等，最多 15 分钟。@SIZE@、@NAME@ 由 grab_and_train.sh 填。
import hashlib, os, shutil, time
src = "/content/drive/MyDrive/manchutrans_colab/@NAME@"
for _ in range(60):
    if os.path.exists(src) and os.path.getsize(src) == @SIZE@:
        break
    time.sleep(15)
if os.path.exists(src) and os.path.getsize(src) == @SIZE@:
    shutil.copyfile(src, "/content/mt_drive.tar")
    h = hashlib.md5()
    with open("/content/mt_drive.tar", "rb") as f:
        while b := f.read(1 << 24):
            h.update(b)
    os.replace("/content/mt_drive.tar", "/content/mt.tar")
    print(h.hexdigest())
else:
    print("云盘里没有或还没传完")
