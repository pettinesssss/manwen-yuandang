"""从维基文库下载后世汉文本，给专名定写法用（2026-12-07，制作人同意下载；做法 Claude 定）。

书：《清實錄》的滿洲實錄、太祖高皇帝實錄（康熙本；乾隆本維基文庫只有序）、太宗文皇帝實錄，《清史稿》全书。都是公版（PD-old）。
每本按"书名/..."前缀列出全部子页，每次取 50 页原文（wikitext），存成一个 txt。慢慢取，每次请求间隔 1 秒。
输出：00_raw_sources/later_texts/<书>.txt（不进 git）
用法：python scripts/dl_wikisource.py
"""
import json
import time
import urllib.parse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "00_raw_sources" / "later_texts"
API = "https://zh.wikisource.org/w/api.php"
UA = "manchutrans-research/0.1 (offline research; contact via wikisource not provided)"
BOOKS = {"滿洲實錄": "清實錄/滿洲實錄", "太祖實錄": "清實錄/太祖高皇帝實錄 (康熙本)", "太宗實錄": "清實錄/太宗文皇帝實錄", "清史稿": "清史稿"}


def get(params):
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json", "formatversion": "2"})
    for k in range(5):  # 走 curl：Python 自带的 urllib 一请求就回 429，curl 同样的请求回 200（2026-12-07 试的）
        r = subprocess.run(["curl", "-s", "--compressed", "-A", UA, "-w", "\n%{http_code}", url], capture_output=True)
        body, _, code = r.stdout.rpartition(b"\n")
        time.sleep(1)
        if code == b"200":
            return json.loads(body)
        print("重试", k + 1, code.decode(), flush=True)
        time.sleep(10 * (k + 1))
    raise SystemExit("取不到：" + url)


def titles(prefix):
    out, cont = [prefix], {}
    while True:
        d = get({"action": "query", "list": "allpages", "apnamespace": 0, "apprefix": prefix + "/", "aplimit": 500,
                 "apfilterredir": "nonredirects", **cont})
        out += [p["title"] for p in d["query"]["allpages"]]
        if "continue" not in d:
            return out
        cont = d["continue"]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, prefix in BOOKS.items():
        f = OUT / f"{name}.txt"
        if f.exists() and f.stat().st_size > 0:
            print(name, "已有，跳过")
            continue
        ts = titles(prefix)
        parts = []
        for i in range(0, len(ts), 50):
            d = get({"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main", "titles": "|".join(ts[i:i + 50])})
            for p in d["query"]["pages"]:
                if p.get("revisions"):
                    parts.append(f"=== {p['title']} ===\n" + p["revisions"][0]["slots"]["main"]["content"])
            print(name, min(i + 50, len(ts)), "/", len(ts), flush=True)
        f.write_text("\n\n".join(parts), encoding="utf-8")
        print(name, len(ts), "页", f.stat().st_size // 1024, "KB", flush=True)


if __name__ == "__main__":
    main()
