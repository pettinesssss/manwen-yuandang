# 释放本地没记录、但服务器上还开着的 Colab 机器（colab stop 只认本地记录过的）。
# 用 colab 命令行自带的 Python 跑：~/.local/share/uv/tools/google-colab-cli/bin/python unassign_stray.py [机器名 ...]
# 不给机器名就只列出来，不释放。
import sys
from colab_cli.common import state

local, assignments = state.sync_sessions()
known = {s.endpoint for s in local.values()}
for a in assignments:
    tag = "本地有记录" if a.endpoint in known else "本地没记录"
    print(a.endpoint, a.accelerator.value, a.variant.name, tag)
    if a.endpoint in sys.argv[1:]:
        state.client.unassign(a.endpoint)
        print("  已释放")
