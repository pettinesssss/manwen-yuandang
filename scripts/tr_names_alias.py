"""换专名表以后，挑出"表上写法和译文写法一个字都不重"的组合给制作人逐个定"换"还是"留"（2026-12-07，做法 Claude 定）。

这类组合硬换会换错（mergen 表上"墨爾根"，译文里"睿親王"的"睿"其实对），所以先给制作人看。
重叠一个字以上的（楚琥爾 → 楚虎爾）不进这张表，以后由脚本照表直接换。

用法：python scripts/tr_names_alias.py [--min 3]
输出：05_translation/run/names_alias_pick.html；制作人点选后下载 names_alias_review.json
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "05_translation" / "run"
PAT = re.compile(r"词 (\S+) 专名表写「(.+?)」，译文报的是「(.+?)」")


def books():
    return ["huang", "ze"] + [r["ce"] for r in csv.DictReader(open(ROOT / "01_data_prep" / "ce_list.csv", encoding="utf-8"))
                              if r["ce"] not in ("荒字", "昃字")]


def pairs():
    """各册最后一次检查里，不过的专名组合：(满文, 表上写法, 译文写法) -> [(册, 页), ...]"""
    out = defaultdict(list)
    for b in books():
        f = RUN / b / "pages.jsonl"
        if not f.exists():
            continue
        last = {}
        for ln in f.read_text(encoding="utf-8").splitlines():
            x = json.loads(ln)
            last[x["key"]] = x
        for k, x in last.items():
            for p in x["problems"]:
                m = PAT.search(p["msg"]) if p["fail"] else None
                if m:
                    out[(m[1], m[2], m[3])].append((b, k))
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    mn = int(sys.argv[sys.argv.index("--min") + 1]) if "--min" in sys.argv else 3
    show = {"huang": "荒字", "ze": "昃字"}
    allp = pairs()
    sel = {k: v for k, v in allp.items() if not set(k[1]) & set(k[2]) and len(v) >= mn}
    rows = defaultdict(list)
    for (tok, want, got), where in sorted(sel.items(), key=lambda kv: -len(kv[1])):
        exs, seen = [], set()
        for b, key in where:
            if b in seen or len(exs) >= 2:
                continue
            d = json.loads((RUN / b / "out" / f"{key}.json").read_text(encoding="utf-8"))
            gl, bh = d.get("gloss", []), str(d.get("baihua", ""))
            for n in d.get("names", []):
                i = n.get("i")
                if str(n.get("zh", "")).strip() == got and isinstance(i, int) and 0 <= i < len(gl):
                    man = " ".join(str(g.get("tok", "")) for g in gl[max(0, i - 3):i + 4])
                    j = bh.find(got)
                    exs.append({"where": f"{show.get(b, b)} {key}", "man": man,
                                "zh": f"…{bh[max(0, j - 16):j + len(got) + 16]}…" if j >= 0 else "（白话里没找到这个写法）"})
                    seen.add(b)
                    break
        books_ = Counter(show.get(b, b) for b, _ in where)
        rows[tok].append({"want": want, "got": got, "n": len(where),
                          "ce": "、".join(f"{c}{v}" for c, v in books_.most_common(4)) + ("等" if len(books_) > 4 else ""),
                          "ex": exs})
    data = [{"m": t, "want": v[0]["want"], "alts": v} for t, v in sorted(rows.items(), key=lambda kv: -sum(a["n"] for a in kv[1]))]
    page = TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")).replace(
        "__N__", str(sum(len(r["alts"]) for r in data))).replace("__T__", str(len(data))).replace("__MIN__", str(mn))
    (RUN / "names_alias_pick.html").write_text(page, encoding="utf-8")
    left = sum(len(v) for k, v in allp.items() if not set(k[1]) & set(k[2]) and len(v) < mn)
    print(f"短表 {len(data)} 个满文、{sum(len(r['alts']) for r in data)} 种写法；没进表的不重字组合还有 {left} 处（不到 {mn} 处的）")


TEMPLATE = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>专名换不换</title>
<style>
body{margin:0;font:14px/1.6 "Microsoft YaHei",sans-serif;background:#fbfaf7;color:#222}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:12px 20px;z-index:2}
h1{font-size:19px;margin:0 0 4px}.meta{font-size:13px;color:#555}
button{font-size:15px;padding:6px 16px;margin-right:10px;cursor:pointer}
.row{background:#fff;border:1px solid #e3e0d8;margin:10px 20px;padding:10px 14px;border-radius:4px}
.hd{font-weight:bold;font-size:15px}.hd .m{font-family:Consolas,monospace}
.alt{margin:8px 0 4px 10px;padding-left:10px;border-left:4px solid #c9c4b8}.alt.keep{border-left-color:#2a6fb0}
.c{color:#777;font-size:12px}.ex{color:#555;font-size:12px;margin-left:12px}.man{font-family:Consolas,monospace;color:#365}
label{margin-right:18px;cursor:pointer}
</style>
<header><h1>专名换不换（__T__ 个满文、__N__ 种写法，表上写法和译文写法一个字都不重、出现 __MIN__ 处以上的）</h1>
<div class="meta">每行是"专名表上的写法"和"译文里的另一种写法"。<b>换</b> = 这种写法是错的或不统一，照表换掉；<b>留</b> = 这种写法在那种场合也对（比如"睿親王"的"睿"），以后检查也认它，不换。
默认都是"换"。下面灰字是两处例子：满文前后几个词，和白话里那一句。选的东西浏览器会自动记着。看完按"存下来"，把下载的 names_alias_review.json 交给 Claude。</div>
<div style="margin-top:8px"><button onclick="save()">存下来</button><span id="cnt" class="meta"></span></div></header>
<div id="list"></div>
<script>
const D=__DATA__, KEY="names_alias_v1";
const st=JSON.parse(localStorage.getItem(KEY)||"{}");
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const id=(r,a)=>r.m+"|"+a.got;
function render(){
 document.getElementById("list").innerHTML=D.map((r,k)=>`<div class="row"><div class="hd">${k+1}. <span class="m">${esc(r.m)}</span> 专名表写「${esc(r.want)}」</div>`+
  r.alts.map((a,j)=>{const v=st[id(r,a)]||"换";
   return `<div class="alt ${v==="留"?"keep":""}">译文写「<b>${esc(a.got)}</b>」 <span class="c">${a.n} 处（${esc(a.ce)}）</span><br>`+
    `<label><input type="radio" name="a${k}_${j}" ${v==="换"?"checked":""} onchange="pick('${esc(id(r,a))}','换')"> 换成「${esc(r.want)}」</label>`+
    `<label><input type="radio" name="a${k}_${j}" ${v==="留"?"checked":""} onchange="pick('${esc(id(r,a))}','留')"> 留（这种写法也对）</label>`+
    a.ex.map(e=>`<div class="ex">${esc(e.where)}：<span class="man">${esc(e.man)}</span><br>${esc(e.zh)}</div>`).join("")+`</div>`}).join("")+`</div>`).join("");
 document.getElementById("cnt").textContent=`选了"留"的 ${Object.values(st).filter(v=>v==="留").length} 种`;
}
function pick(k,v){st[k]=v; localStorage.setItem(KEY,JSON.stringify(st)); render()}
function save(){const o={}; D.forEach(r=>r.alts.forEach(a=>o[id(r,a)]=st[id(r,a)]||"换"));
 const a=document.createElement("a"); a.href=URL.createObjectURL(new Blob([JSON.stringify(o,null,1)],{type:"application/json"}));
 a.download="names_alias_review.json"; a.click()}
render();
</script></html>
"""

if __name__ == "__main__":
    main()
