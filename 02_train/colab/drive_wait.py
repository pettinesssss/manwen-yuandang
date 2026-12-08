# 问 Colab 要一个挂云盘的同意网址，打印出来，然后每 10 秒看一眼制作人点没点同意；点了就退出码 0。
# 网址和查法跟 colab drivemount 里的一样，只是不用人按回车。用 colab 命令行自带的 Python 跑：
#   ~/.local/share/uv/tools/google-colab-cli/bin/python drive_wait.py <会话名>
# 只问、只查（dryrun），不代点同意；真正挂盘还是 colab drivemount。
import json
import sys
import time

from colab_cli.auth import get_credentials
from colab_cli.common import state
from colab_cli.utils import get_status_code

s = state.get_session(sys.argv[1])
url = f"{state.client.colab_domain}/tun/m/credentials-propagation/{s.endpoint}"
params = {"authuser": "0", "authtype": "dfs_ephemeral", "version": "2", "dryrun": "true", "propagate": "true", "record": "false"}
creds = get_credentials(state.client_oauth_config, provider=state.auth_provider)


def ask():
    r = creds.request("GET", url, params=params)
    token = json.loads(r.text.split("\n", 1)[-1]).get("token") if get_status_code(r) == 200 else None
    r = creds.request("POST", url, params=params, headers={"x-goog-colab-token": token}, files={"file_id": (None, "empty.ipynb")})
    return json.loads(r.text.split("\n", 1)[-1])


shown = False
for _ in range(1080):  # 最多等 3 小时
    try:
        d = ask()
        if d.get("success"):
            print("云盘已同意", flush=True)
            sys.exit(0)
        if not shown and d.get("unauthorized_redirect_uri"):
            print("云盘同意网址", d["unauthorized_redirect_uri"], flush=True)
            shown = True
    except Exception as e:  # 断一下网不算完
        print("查询出错", type(e).__name__, flush=True)
    time.sleep(10)
sys.exit(1)
