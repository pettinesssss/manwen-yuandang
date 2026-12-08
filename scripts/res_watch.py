"""跑的时候每 15 秒记一次显存和内存，峰值写进 json（每次都覆盖写，被停掉也留得下）。

用法：python scripts/res_watch.py <输出.json> <进程名正则>
显存记整块 R9700 的用量，开头那一次当底数；内存记名字对得上正则的进程合计（专用内存，Private Bytes）。
"""
import json
import subprocess
import sys
import time

sys.path.insert(0, "~/.gpu")
from gpu_run import the_gpu  # noqa: E402

PS = ("$ErrorActionPreference='SilentlyContinue';"
      "(Get-Counter '\\GPU Adapter Memory({luid}_phys_0)\\Dedicated Usage').CounterSamples|%{{'A '+[int64]$_.CookedValue}};"
      "Get-Process|?{{$_.ProcessName -match '{pat}'}}|%{{'P '+$_.Id+' '+$_.PrivateMemorySize64+' '+$_.ProcessName}}")


def main():
    out, pat = sys.argv[1], sys.argv[2]
    g = the_gpu()
    cmd = ["powershell.exe", "-NoProfile", "-Command", PS.format(luid=g[2], pat=pat)]
    st = {"base_vram_gb": None, "peak_vram_gb": 0.0, "peak_ram_gb": 0.0, "peak_ram_procs": {}, "samples": 0}
    t0 = time.time()
    while True:
        o = subprocess.run(cmd, capture_output=True, timeout=60, creationflags=0x08000000).stdout.decode("mbcs", "replace")
        vram, procs = None, {}
        for line in o.splitlines():
            p = line.split()
            if p[:1] == ["A"]:
                vram = int(p[1]) / 2**30
            elif p[:1] == ["P"] and len(p) >= 4:
                procs[f"{p[3]}({p[1]})"] = int(p[2]) / 2**30
        if vram is not None:
            if st["base_vram_gb"] is None:
                st["base_vram_gb"] = round(vram, 2)
            st["peak_vram_gb"] = round(max(st["peak_vram_gb"], vram), 2)
        ram = sum(procs.values())
        if ram > st["peak_ram_gb"]:
            st["peak_ram_gb"] = round(ram, 2)
            st["peak_ram_procs"] = {k: round(v, 2) for k, v in procs.items()}
        st["samples"] += 1
        st["minutes"] = round((time.time() - t0) / 60, 1)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        time.sleep(15)


if __name__ == "__main__":
    main()
