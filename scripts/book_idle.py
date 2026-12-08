"""见缝插针认全书：显卡没人用、没人排队才拿来认；上一次卡先认满 15 分钟，之后有别的会话排队就认完手上这一页、交还显卡
（制作人 2026-12-02 定，一次多久、让出来隔多久是 Claude 定的）。没人排队就一直认下去。

用法：uv run python scripts/book_idle.py <模型名> <输出目录> [--hours 0-24] [--pages 页码文件.txt]
双击 02_train/认全书.bat 是同一条。一直开着，认完全书自己退出；关掉窗口就停，已认的页都在，重开接着认。
默认全天都开（制作人 2026-12-02 定）；--hours 8-22 只在这个钟点内认，到点停、第二天自己接着来。同一时间只能开一个。

和直接排队的不同：从不抢在别人前面。显存被人手动占着（ComfyUI、LM Studio 加载着模型）也只等，不去卸别人的模型。
"""
import argparse
import msvcrt
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_ocr as B  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GPU = Path.home() / ".gpu"
QUIET = 20        # 显卡连着空这么多秒才上，免得插在别人连着跑的两条命令中间
SLICE_MIN = 15    # 上一次卡至少认这么多分钟再让
REST, REST_QUIET = 15 * 60, 120  # 让给别人以后这么多秒内，要连着空 120 秒才再上，免得别人每个空当都被占 15 分钟
NEED_VRAM = 18    # GB，模型占约 15.6
MEM_RETRY = 300   # 内存不够时隔多久再试


def gpu():
    if str(GPU) not in sys.path:
        sys.path.insert(0, str(GPU))
    import gpu_run
    return gpu_run


def someone_waiting():
    """有没有别的活在排队（自己拿着卡时用；自己不在队里）。"""
    return bool(gpu().queue_list())


def busy():
    """显卡现在为什么不能用；空着返回 ""。"""
    g = gpu()
    if g.holders():
        return "别的活在用显卡"
    if g.queue_list():
        return "有别的活在排队"
    card, used, _ = g.vram_info()
    if card and used is not None and (card[1] - used) / 2 ** 30 < NEED_VRAM:
        return "显存被占着"
    return ""


def loop(run_once, remaining, hours, busy=busy, sleep=time.sleep, clock=time.time, in_hours=B.in_hours, say=print):
    """run_once() 拿卡认一阵，返回退出码：0 认完、5 到钟点、6 让给别人、4 内存不够，别的算出错。"""
    quiet, why, errs, gave = clock(), None, 0, None
    while remaining():
        now = "没到钟点" if not in_hours(hours) else busy()
        if now:
            if now != why:
                say(f"等着：{now}，还剩 {remaining()} 页")
            quiet, why = clock(), now
            sleep(60 if now == "没到钟点" else 5)
            continue
        resting = gave is not None and clock() - gave < REST
        if clock() - quiet < (REST_QUIET if resting else QUIET):
            sleep(5)
            continue
        why, before = None, remaining()
        r = run_once()
        say(f"这一趟认了 {before - remaining()} 页，还剩 {remaining()} 页（{ {0: '认完', 4: '内存不够', 5: '到钟点', 6: '有人排队，交还显卡'}.get(r, f'出错，退出码 {r}') }）")
        errs = 0 if r in (0, 4, 5, 6) else errs + 1
        if errs >= 3:
            return 1
        if r == 6:
            gave = clock()
        if r == 4:
            sleep(MEM_RETRY)
        quiet = clock()
    say("全书认完")
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("out")
    ap.add_argument("--hours", default="0-24")
    ap.add_argument("--pages")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    lock = open(out / "idle.lock", "a")
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        sys.exit("已经有一个在跑了，不用再开")
    rows = B.pick(B.load_manifest(), pages=B.parse_pages(a.pages) if a.pages else None)
    want = {int(r["page_1969"]) for r in rows}

    def say(s):
        s = f"{time.strftime('%m-%d %H:%M:%S')} {s}"
        print(s, flush=True)
        with open(out / "idle.log", "a", encoding="utf-8") as f:
            f.write(s + "\n")

    def remaining():
        return len(want - set(B.load_results(out)))

    def run_once():  # --no-free：不替自己去卸 ComfyUI、LM Studio
        with open(out / "idle_run.log", "ab") as f:
            return subprocess.run([sys.executable, str(GPU / "gpu_run.py"), "--name", "满文见缝插针认书", "--heavy", "--no-free", "--",
                                   "bash", "02_train/run_book_ocr.sh", a.model, a.out, "--yield", str(SLICE_MIN), "--hours", a.hours,
                                   *(["--pages", a.pages] if a.pages else [])],
                                  cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode

    say(f"开始，还剩 {remaining()} 页")
    sys.exit(loop(run_once, remaining, tuple(int(x) for x in a.hours.split("-")), say=say))


if __name__ == "__main__":
    main()
